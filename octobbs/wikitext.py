"""Turn Wikipedia wikitext into safe, readable article blocks.

This is deliberately conservative: it keeps prose, headings, lists, bold/italic
and internal links, and drops templates, references, tables and files.  Every
string that reaches HTML is escaped here; link placeholders are replaced only
after the importer has resolved them to local articles.
"""

from __future__ import annotations

import html
import re
from typing import Any

# Sections that are apparatus rather than encyclopaedia prose.  "See also" is
# still parsed so its links survive, but its body is not rendered.
SKIP_SECTION_TITLES = {
    "references",
    "external links",
    "further reading",
    "see also",
    "notes",
    "footnotes",
    "explanatory notes",
    "bibliography",
    "citations",
    "sources",
    "general references",
    "works cited",
    "literature cited",
    "gallery",
}

HEADING_RE = re.compile(r"^(={2,6})[ \t]*(.+?)[ \t]*\1[ \t]*$", re.M)
LINK_RE = re.compile(r"\[\[([^\[\]]{1,400})\]\]")
TAXOBOX_RE = re.compile(
    r"\{\{\s*(speciesbox|automatic[ _]taxobox|subspeciesbox|taxobox|paraphyletic[ _]group)\b",
    re.I,
)

PLACEHOLDER_RE = re.compile(r"\x02L(\d+)\x03")


def collapse(text: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", text).strip()


def remove_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def _split_params(text: str, separator: str = "|") -> list[str]:
    """Split at top-level separators, respecting nested templates and links."""
    parts: list[str] = []
    buf: list[str] = []
    curly = 0
    square = 0
    in_ref = False
    i = 0
    while i < len(text):
        if text.startswith("<ref", i):
            in_ref = True
        elif in_ref and text.startswith("</ref>", i):
            in_ref = False
            buf.append("</ref>")
            i += 6
            continue
        if not in_ref:
            two = text[i : i + 2]
            if two == "{{":
                curly += 1
            elif two == "}}" and curly:
                curly -= 1
            elif two == "[[":
                square += 1
            elif two == "]]" and square:
                square -= 1
            elif text[i] == separator and curly == 0 and square == 0:
                parts.append("".join(buf))
                buf = []
                i += 1
                continue
        buf.append(text[i])
        i += 1
    parts.append("".join(buf))
    return parts


def _matching_braces(text: str, start: int) -> int:
    depth = 0
    i = start
    while i < len(text) - 1:
        two = text[i : i + 2]
        if two == "{{":
            depth += 1
            i += 2
            continue
        if two == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                return i
            continue
        i += 1
    return -1


def _matching_link(text: str, start: int) -> int:
    depth = 0
    i = start
    while i < len(text) - 1:
        two = text[i : i + 2]
        if two == "[[":
            depth += 1
            i += 2
            continue
        if two == "]]":
            depth -= 1
            i += 2
            if depth == 0:
                return i
            continue
        i += 1
    return -1


def strip_refs(text: str) -> str:
    text = re.sub(r"<ref[^>]*/\s*>", "", text, flags=re.I)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.I | re.S)
    text = re.sub(r"<references[^>]*/\s*>", "", text, flags=re.I)
    text = re.sub(r"<references[^>]*>.*?</references>", "", text, flags=re.I | re.S)
    return text


def _expand_template(inner: str) -> str:
    parts = _split_params(inner)
    if not parts:
        return ""
    name = parts[0].strip().lstrip(":").lower()
    if name.startswith("template:"):
        name = name[9:].strip()
    if name.startswith("subst:"):
        name = name[6:].strip()

    if name in {"!", "vert"}:
        return "|"
    if name in {"=", "eq"}:
        return "="
    if name in {"nbsp", "sp", "_"}:
        return " "
    if name in {"ndash", "mdash", "em dash", "en dash"}:
        return "-"
    if name in {"convert", "cvt"}:
        vals = [p.strip() for p in parts[1:] if p.strip()]
        if not vals:
            return ""
        # Keep the source measurement.  Expand only the eN shorthand, which
        # otherwise reads as "3.3 e6tonne" in imported prose.
        def measurement(number: str, unit: str) -> str:
            match = re.fullmatch(r"e([369])([A-Za-z][A-Za-z -]*)", unit)
            if match:
                scale = {"3": "thousand", "6": "million", "9": "billion"}[match.group(1)]
                name = match.group(2).strip()
                if not name.endswith("s"):
                    name += "s"
                return f"{number} {scale} {name}"
            return f"{number} {unit}".strip()

        if len(vals) >= 4 and vals[1].lower() in {"to", "and", "-", "–"}:
            return f"{vals[0]} {vals[1]} {vals[2]} {vals[3]}"
        if len(vals) >= 2:
            return measurement(vals[0], vals[1])
        return vals[0]
    if name in {"fraction", "frac"}:
        vals = [p.strip() for p in parts[1:] if p.strip()]
        return "/".join(vals[:2])
    if name == "circa":
        vals = [p.strip() for p in parts[1:] if p.strip()]
        return ("c. " + vals[0]) if vals else "c."
    if name in {"lang", "transl", "transliteration", "lit", "gloss"}:
        vals = [p.strip() for p in parts[1:] if p.strip()]
        return vals[-1] if vals else ""
    if name.startswith("lang-"):
        vals = [p.strip() for p in parts[1:] if p.strip()]
        return vals[-1] if vals else ""
    if name in {"ill", "interlanguage link", "interlanguage link multi"}:
        vals = [p.strip() for p in parts[1:] if p.strip()]
        return vals[0] if vals else ""
    if name in {"abbr", "tooltip"}:
        vals = [p.strip() for p in parts[1:] if p.strip()]
        return vals[0] if vals else ""
    if name in {"nowrap", "nobr", "small", "big", "center", "left", "right", "em", "strong", "b", "i"}:
        vals = [p.strip() for p in parts[1:] if p.strip()]
        return vals[-1] if vals else ""
    if name in {
        "plainlist",
        "ubl",
        "unbulleted list",
        "hlist",
        "flatlist",
        "div col",
        "div col end",
        "columns-list",
        "col-begin",
        "col-end",
        "col-break",
    }:
        vals = [p.strip() for p in parts[1:] if p.strip()]
        return "\n".join(vals)
    return ""


def strip_templates(text: str) -> str:
    # Replace innermost templates first so nested wrappers resolve outwards.
    pattern = re.compile(r"\{\{([^{}]*)\}\}")
    for _ in range(12):
        replaced = pattern.sub(lambda m: _expand_template(m.group(1)), text)
        if replaced == text:
            break
        text = replaced
    # Any unclosed template markup is not prose; drop the braces and keep text.
    if "{{" in text or "}}" in text:
        text = text.replace("{{", " ").replace("}}", " ")
    return text


def strip_tables(text: str) -> str:
    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"\{\|.*?\|\}", "", text, flags=re.S)
    return text


def strip_namespace_links(text: str) -> str:
    """Remove files, categories and other namespace links, keep article links."""
    out: list[str] = []
    i = 0
    while i < len(text):
        start = text.find("[[", i)
        if start < 0:
            out.append(text[i:])
            break
        out.append(text[i:start])
        end = _matching_link(text, start)
        if end < 0:
            break
        inner = text[start + 2 : end - 2]
        prefix = inner.split("|", 1)[0].strip().lower()
        namespace = prefix.split(":", 1)[0] if ":" in prefix else ""
        if namespace in {
            "file",
            "image",
            "media",
            "category",
            "template",
            "special",
            "wikipedia",
            "portal",
            "help",
            "talk",
            "user",
            "module",
            "draft",
            "book",
            "timedtext",
        }:
            i = end
            continue
        out.append(text[start:end])
        i = end
    return "".join(out)


def _plain_markup(text: str) -> str:
    text = strip_refs(text)
    text = strip_templates(text)
    text = LINK_RE.sub(lambda m: m.group(1).split("|")[-1], text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"'{2,}", "", text)
    return collapse(html.unescape(text))


def _clean_heading(text: str) -> str:
    return _plain_markup(text).strip(" =")


def redirect_target(raw: str) -> str | None:
    match = re.match(r"\s*#redirect\s*\[\[([^\]|#]+)", raw, flags=re.I)
    if not match:
        return None
    target = match.group(1).strip().replace("_", " ")
    return target[:1].upper() + target[1:] if target else None


def extract_categories(raw: str) -> list[str]:
    found: list[str] = []
    for match in re.finditer(r"\[\[\s*category\s*:\s*([^\]|]+)", raw, flags=re.I):
        name = collapse(html.unescape(match.group(1))).replace("_", " ")
        if name and name.lower() not in {c.lower() for c in found}:
            found.append(name[:1].upper() + name[1:])
    return found


def _clean_taxo_value(value: str) -> str:
    value = strip_refs(value)
    value = strip_templates(value)
    value = LINK_RE.sub(lambda m: m.group(1).split("|")[-1], value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = value.replace("'''", "").replace("''", "")
    return collapse(html.unescape(value))


def extract_taxobox(raw: str) -> dict[str, str]:
    match = TAXOBOX_RE.search(raw)
    if not match:
        return {}
    end = _matching_braces(raw, match.start())
    if end < 0:
        return {}
    inner = strip_refs(raw[match.start() + 2 : end - 2])
    parts = _split_params(inner)
    values: dict[str, str] = {}
    for part in parts[1:]:
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip().lower()
        if key and key not in values:
            values[key] = _clean_taxo_value(value)
    return values


def _levels(raw: str) -> tuple[str, list[dict[str, Any]]]:
    matches = list(HEADING_RE.finditer(raw))
    preamble = raw[: matches[0].start()] if matches else raw
    sections: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        title = _clean_heading(match.group(2))
        if not title:
            continue
        sections.append(
            {
                "level": len(match.group(1)),
                "title": title,
                "text": raw[start:end],
            }
        )
    return preamble, sections


def _render_inline(text: str, links: list[dict[str, Any]]) -> str:
    text = strip_refs(text)
    text = strip_templates(text)
    text = strip_tables(text)
    text = strip_namespace_links(text)
    text = html.unescape(text)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]{1,500}>", " ", text)
    # External links keep their label, never their URL, in the prose.
    text = re.sub(
        r"\[(?:https?:)?//[^\s\]<]+(?:\s+([^\]]*))?\]",
        lambda m: m.group(1) or "",
        text,
    )

    def link_replacement(match: re.Match[str]) -> str:
        inner = match.group(1)
        body = inner.split("|")
        target = body[0].strip()
        label = body[-1].strip() if len(body) > 1 else target
        if target.startswith("#"):
            return _plain_markup(label)
        target = target.split("#", 1)[0].strip().replace("_", " ")
        if not target:
            return _plain_markup(label)
        target = target[:1].upper() + target[1:]
        clean_label = _plain_markup(label) or target
        ordinal = len(links)
        links.append({"ord": ordinal, "target": target, "label": clean_label})
        return f"\x02L{ordinal}\x03"

    text = LINK_RE.sub(link_replacement, text)
    text = re.sub(r"__[A-Z]+__", "", text)
    text = re.sub(r"\{\{.*?\}\}", "", text)
    text = collapse(text)
    escaped = html.escape(text, quote=False)
    escaped = re.sub(r"'''''(.*?)'''''", r"<strong><em>\1</em></strong>", escaped, flags=re.S)
    escaped = re.sub(r"'''(.*?)'''", r"<strong>\1</strong>", escaped, flags=re.S)
    escaped = re.sub(r"''(.*?)''", r"<em>\1</em>", escaped, flags=re.S)
    return escaped


def _parse_blocks(text: str, links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    text = strip_refs(text)
    text = strip_templates(text)
    text = strip_tables(text)
    text = strip_namespace_links(text)
    blocks: list[dict[str, Any]] = []
    paragraph: list[str] = []
    list_kind: str | None = None
    items: list[str] = []

    def flush_paragraph() -> None:
        if not paragraph:
            return
        rendered = _render_inline(" ".join(paragraph), links)
        if rendered:
            blocks.append({"type": "p", "html": rendered})
        paragraph.clear()

    def flush_list() -> None:
        nonlocal list_kind
        if list_kind and items:
            blocks.append({"type": list_kind, "items": list(items)})
        items.clear()
        list_kind = None

    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            flush_paragraph()
            flush_list()
            continue
        if line.startswith("{|") or line.startswith("|}") or line.startswith("|") or line.startswith("!"):
            continue
        if re.match(r"^={2,6}\s*.+?\s*={2,6}$", line):
            flush_paragraph()
            flush_list()
            continue
        if line.startswith("----"):
            flush_paragraph()
            flush_list()
            continue
        list_match = re.match(r"^([*#]+)\s*(.*)$", line)
        if list_match:
            flush_paragraph()
            kind = "ol" if list_match.group(1)[-1] == "#" else "ul"
            if list_kind and list_kind != kind:
                flush_list()
            list_kind = kind
            rendered = _render_inline(list_match.group(2), links)
            if rendered:
                items.append(rendered)
            continue
        if re.match(r"^[;:]\s*", line):
            flush_list()
            paragraph.append(re.sub(r"^[;:]\s*", "", line))
            continue
        flush_list()
        paragraph.append(line)
    flush_paragraph()
    flush_list()
    return blocks


def blocks_to_html(blocks: list[dict[str, Any]]) -> str:
    out: list[str] = []
    for block in blocks:
        kind = block["type"]
        if kind == "p":
            out.append(f"<p>{block['html']}</p>")
        elif kind in {"ul", "ol"}:
            rendered = "".join(f"<li>{item}</li>" for item in block["items"])
            out.append(f"<{kind}>{rendered}</{kind}>")
        elif kind == "h2":
            out.append(f"<h2>{html.escape(block['text'])}</h2>")
        elif kind == "h3":
            out.append(f"<h3>{html.escape(block['text'])}</h3>")
    return "\n".join(out)


def html_to_plain(
    fragment: str, links: list[dict[str, Any]] | None = None
) -> str:
    labels = {int(link["ord"]): link["label"] for link in (links or [])}

    def replace_placeholder(match: re.Match[str]) -> str:
        return labels.get(int(match.group(1)), "")

    text = PLACEHOLDER_RE.sub(replace_placeholder, fragment)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return collapse(text)


def summarize(
    blocks: list[dict[str, Any]], links: list[dict[str, Any]], limit: int = 320
) -> str:
    for block in blocks:
        if block["type"] == "p":
            text = html_to_plain(block["html"], links)
            if len(text) > limit:
                cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:")
                return cut + "..."
            return text
    return ""


def parse_article(raw: str, title: str) -> dict[str, Any]:
    raw = remove_comments(raw)
    target = redirect_target(raw)
    categories = extract_categories(raw)
    taxobox = extract_taxobox(raw)
    links: list[dict[str, Any]] = []
    preamble, sections = _levels(raw)

    lead_blocks = _parse_blocks(preamble, links)
    body_blocks: list[dict[str, Any]] = list(lead_blocks)
    plain_parts: list[str] = (
        [html_to_plain(blocks_to_html(lead_blocks), links)] if lead_blocks else []
    )

    for section in sections:
        section_title = section["title"]
        level = 2 if section["level"] <= 3 else 3
        title_lower = section_title.lower().strip()
        if title_lower in SKIP_SECTION_TITLES:
            if title_lower == "see also":
                # Keep its internal links in the article's link graph.
                _parse_blocks(section["text"], links)
            continue
        blocks = _parse_blocks(section["text"], links)
        if not blocks:
            continue
        body_blocks.append({"type": "h2" if level == 2 else "h3", "text": section_title})
        body_blocks.extend(blocks)
        plain_parts.append(html_to_plain(blocks_to_html(blocks), links))

    genus = taxobox.get("genus", "").strip()
    species = taxobox.get("species", "").strip()
    binomial = (
        taxobox.get("binomial")
        or taxobox.get("trinomial")
        or (f"{genus} {species}" if genus and species else "")
        or taxobox.get("taxon")
        or ""
    )
    if binomial.lower() in {"fish", "life"}:
        binomial = ""
    elif binomial.lower() == title.lower() and len(binomial.split()) == 1:
        # A genus whose article title is the genus name needs no duplicate line.
        binomial = ""

    body = blocks_to_html(body_blocks)
    plain = collapse(" ".join(part for part in plain_parts if part))
    return {
        "title": title,
        "redirect": target,
        "categories": categories,
        "taxobox": taxobox,
        "scientific_name": binomial,
        "status": taxobox.get("status", ""),
        "summary": summarize(lead_blocks, links),
        "body": body,
        "plain": plain,
        "links": links,
        "section_count": sum(1 for b in body_blocks if b["type"] in {"h2", "h3"}),
    }
