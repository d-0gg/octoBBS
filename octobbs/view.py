"""HTML views.  Everything here is rendered on the server; no client fetches."""

from __future__ import annotations

import html
import urllib.parse
from typing import Any, Iterable

from . import __version__, WIKIPEDIA_LICENSE, WIKIPEDIA_LICENSE_URL
from .art import arrow_svg, fish_svg, search_svg
from .db import article_href
from .taxonomy import HABITAT_LABELS

ESC = html.escape

# The reference screen gives each row its own hue, in this order.
TONES = ("gold", "salmon", "lilac", "pink", "lime", "butter")

# IUCN short codes, spelled out for the at-a-glance strip.
STATUS_WORDS = {
    "LC": "LEAST CONCERN",
    "NT": "NEAR THREATENED",
    "VU": "VULNERABLE",
    "EN": "ENDANGERED",
    "CR": "CRITICALLY ENDANGERED",
    "EW": "EXTINCT IN THE WILD",
    "EX": "EXTINCT",
    "DD": "DATA DEFICIENT",
    "NE": "NOT EVALUATED",
}


def esc(value: Any) -> str:
    return ESC(str(value), quote=True)


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    return f"{count:,} {singular if count == 1 else (plural_form or singular + 'S')}"


def catalogue_span(stats: dict[str, int]) -> str:
    """Home count: downloaded files, or progress through the plain-text catalogue."""
    loaded = stats.get("articles", 0)
    total = stats.get("catalog_total", 0)
    if total > loaded:
        return f"<span>{loaded:,} OF {total:,} DOWNLOADED</span>"
    return f"<span>{loaded:,} FILES</span>"


def date_only(value: str | None) -> str:
    if not value:
        return "UNKNOWN"
    return value[:10]


def safe_url(url: str | None) -> str:
    return url if url and url.startswith(("https://", "http://")) else ""


def external(url: str | None, label: str, cls: str = "") -> str:
    href = safe_url(url)
    if not href:
        return f"<span>{esc(label)}</span>"
    class_attr = f' class="{cls}"' if cls else ""
    return (
        f'<a href="{esc(href)}"{class_attr} rel="noopener noreferrer" '
        f'target="_blank">{esc(label)}</a>'
    )


def layout(
    *,
    page_title: str,
    body: str,
    status: str,
    meta: dict[str, str],
    stats: dict[str, int],
    page_class: str = "",
    page_swatch: str = "",
    description: str = "A local-only, offline encyclopedia of fish and marine life.",
) -> str:
    edition = meta.get("edition", "sample")
    badge = "SAMPLE" if edition == "sample" else "LOCAL"
    badge_class = "badge sample" if edition == "sample" else "badge"
    count = f"{stats.get('articles', 0):,} FILES"
    swatch_attr = f' data-swatch="/media/{esc(page_swatch)}"' if page_swatch else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<meta name="description" content="{esc(description)}">
<title>{esc(page_title)} / octoBBS</title>
<link rel="icon" type="image/png" href="/static/mascot.png">
<link rel="stylesheet" href="/static/styles.css?v={esc(__version__)}">
</head>
<body>
<a class="skip" href="#main">SKIP TO CONTENT</a>
<div class="stage">
  <div class="bezel">
    <div class="screen">
      <div class="fx" aria-hidden="true"></div>
      <div class="screen-content">
        <header class="chrome">
          <div class="chrome-left">
            <a class="brand" href="/"><img class="brand-mark" src="/static/mascot.png" alt="" width="24" height="24" decoding="async">OCTOBBS</a>
          </div>
          <div class="chrome-right">
            <a class="chrome-link" href="/about">ABOUT</a>
            <span class="{badge_class}">{badge}</span>
            <span class="chrome-stat">{count}</span>
          </div>
        </header>
        <div class="dotrule" aria-hidden="true"></div>
        <div class="screen-scroll" data-scroll>
        <main id="main" class="{page_class}"{swatch_attr}>
{body}
        </main>
        </div>
        <div class="dotrule footer-rule" aria-hidden="true"></div>
        <footer class="statusbar">
          <span class="status">?{esc(status)}</span><span class="cursor" aria-hidden="true"></span>
          <span class="keys">UP/DN MOVE / ENTER OPEN / ESC BACK / / SEARCH</span>
        </footer>
      </div>
    </div>
  </div>
</div>
<script src="/static/app.js?v={esc(__version__)}" defer></script>
</body>
</html>
"""


def _tone_attr(tone: str) -> str:
    return f' data-tone="{esc(tone)}"' if tone else ""


def _menu_row(
    href: str,
    icon: str,
    label: str,
    *,
    tone: str = "gold",
    selected: bool = False,
) -> str:
    state = ' data-selected="true"' if selected else ""
    return (
        f'<a class="menu-row" href="{esc(href)}" data-row{state}{_tone_attr(tone)}>'
        f'<span class="row-icon" aria-hidden="true">{icon}</span>'
        '<span class="row-dots" aria-hidden="true">....</span>'
        f'<span class="row-label">{esc(label)}</span>'
        "</a>"
    )


def _list_row(
    href: str,
    label: str,
    meta: str = "",
    *,
    sci: str = "",
    icon: str | None = None,
    selected: bool = False,
    meta_class: str = "",
    swatch: str = "",
    tone: str = "",
) -> str:
    state = ' data-selected="true"' if selected else ""
    icon_html = (
        f'<span class="row-icon" aria-hidden="true">{icon or arrow_svg()}</span>'
    )
    meta_html = f'<span class="row-meta {meta_class}">{esc(meta)}</span>' if meta else ""
    sci_html = f'<span class="row-sci">{esc(sci)}</span>' if sci else ""
    swatch_attr = f' data-swatch="/media/{esc(swatch)}"' if swatch else ""
    return (
        f'<a class="list-row" href="{esc(href)}" data-row{state}{swatch_attr}{_tone_attr(tone)}>'
        f"{icon_html}"
        f'<span class="row-label">{esc(label)}</span>'
        '<span class="leader" aria-hidden="true"></span>'
        f"{sci_html}{meta_html}"
        "</a>"
    )


def home(
    meta: dict[str, str], stats: dict[str, int], groups: Iterable[Any]
) -> str:
    groups = list(groups)
    sample = meta.get("edition", "sample") == "sample"
    note = (
        "SAMPLE COLLECTION / NOT THE FULL IMPORT"
        if sample
        else f"LOCAL FULL EDITION / {stats.get('articles', 0):,} ARTICLES"
    )
    body = f"""
<section class="home" data-autoselect>
  <h1 class="star-title">**** OCTOBBS V1 ****</h1>
  <p class="loadline">LOAD"MARINE LIFE",8,1</p>
  <p class="tagline">A LOCAL ENCYCLOPEDIA OF FISH &amp; MARINE LIFE</p>
  <nav class="menu" aria-label="Main menu">
    {_menu_row("/browse", fish_svg(), "BROWSE", tone="gold", selected=True)}
    {_menu_row("/search", search_svg(), "SEARCH", tone="salmon")}
  </nav>
  <p class="sample-note{'' if sample else ' full'}">{esc(note)}</p>
  <div class="home-meta">
    {catalogue_span(stats)}
    <span>{stats.get('images', 0):,} PLATES</span>
    <span>{len(groups)} GROUPS</span>
  </div>
</section>
"""
    return layout(
        page_title="Home",
        body=body,
        status="READY.",
        meta=meta,
        stats=stats,
        page_class="home-page",
    )


def browse(meta: dict[str, str], stats: dict[str, int], groups: Iterable[Any]) -> str:
    groups = list(groups)
    rows = []
    for index, group in enumerate(groups):
        rows.append(
            _list_row(
                f"/browse/{esc(group['key'])}",
                group["name"],
                plural(int(group["n"]), "FILE"),
                icon=fish_svg(),
                tone=TONES[index % len(TONES)],
            )
        )
    body = f"""
<header class="page-head">
  <h1 class="page-title">**** BROWSE / {len(groups)} GROUPS ****</h1>
  <p class="loadline">LOAD"INDEX",8,1</p>
  <p class="page-note">BROWSE BY KIND. UP/DN TO MOVE, ENTER TO OPEN.</p>
</header>
<nav class="rows" aria-label="Browse groups" data-autoselect>
  {''.join(rows)}
</nav>
<p class="fine">{stats.get('articles', 0):,} FILES / {stats.get('redirects', 0):,} REDIRECTS / {stats.get('images', 0):,} PLATES</p>
"""
    return layout(
        page_title="Browse",
        body=body,
        status=f"{len(groups)} GROUPS",
        meta=meta,
        stats=stats,
        page_class="browse-page",
    )


def group_page(
    meta: dict[str, str],
    stats: dict[str, int],
    group: Any,
    rows: list[Any],
    total: int,
    page: int,
    page_size: int,
) -> str:
    pages = max(1, (total + page_size - 1) // page_size)
    rows_html = []
    first = (page - 1) * page_size
    for index, article in enumerate(rows):
        detail = article["scientific_name"] or HABITAT_LABELS.get(
            article["habitat"], ""
        )
        rows_html.append(
            _list_row(
                article_href(article["title"]),
                article["title"],
                detail,
                meta_class="sci",
                swatch=article["image_id"] or "",
                tone=TONES[(first + index) % len(TONES)],
            )
        )
    pager = []
    if page > 1:
        pager.append(
            _list_row(
                f"/browse/{esc(group['key'])}?page={page-1}",
                "<< PREV",
                f"PAGE {page-1}",
            )
        )
    if page < pages:
        pager.append(
            _list_row(
                f"/browse/{esc(group['key'])}?page={page+1}",
                "NEXT >>",
                f"PAGE {page+1}",
            )
        )
    body = f"""
<header class="page-head">
  <h1 class="page-title">**** BROWSE / {esc(group['name'])} ****</h1>
  <p class="loadline">LOAD&quot;{total:,} FILES&quot;,8,1</p>
  <p class="page-note">{esc(group['blurb'])}</p>
</header>
<nav class="rows" aria-label="{esc(group['name'])} articles" data-autoselect>
  {''.join(rows_html)}
</nav>
<div class="pager-line">
  <span>PAGE {page} OF {pages}</span>
  <span>{total:,} FILES</span>
</div>
<nav class="rows pager" aria-label="Pagination">
  {''.join(pager)}
</nav>
"""
    return layout(
        page_title=group["name"],
        body=body,
        status=f"{total:,} FILES / PAGE {page}",
        meta=meta,
        stats=stats,
        page_class="group-page",
    )


def search_page(
    meta: dict[str, str],
    stats: dict[str, int],
    query: str,
    results: list[dict[str, Any]],
) -> str:
    input_autofocus = " autofocus" if not query else ""
    result_html = ""
    if query:
        rows = []
        for result in results:
            science = result["scientific_name"]
            snippet = result["snippet"] or HABITAT_LABELS.get(
                result["habitat"], ""
            )
            swatch = (
                f' data-swatch="/media/{esc(result["image_id"])}"'
                if result.get("image_id")
                else ""
            )
            rows.append(
                f'<a class="result-row" href="{esc(article_href(result["title"]))}" data-row{swatch}>'
                f'<span class="result-top"><span class="row-icon" aria-hidden="true">{arrow_svg()}</span>'
                f'<span class="result-title">{esc(result["title"])}</span>'
                '<span class="leader" aria-hidden="true"></span>'
                f'<span class="row-sci">{esc(science)}</span></span>'
                f'<span class="result-snippet">{snippet}</span>'
                "</a>"
            )
        if rows:
            result_html = (
                '<p class="result-count">'
                f"{plural(len(results), 'MATCH', 'MATCHES')} FOR &quot;{esc(query)}&quot;"
                "</p>"
                '<nav class="rows results" aria-label="Search results" data-autoselect>'
                + "".join(rows)
                + "</nav>"
            )
        else:
            result_html = f"""
<p class="result-count">NO MATCH FOR &quot;{esc(query)}&quot;.</p>
<nav class="rows" aria-label="Search suggestions" data-autoselect>
  {_list_row("/browse", "BROWSE ALL GROUPS", f"{stats.get('groups', 0)} GROUPS")}
  {_list_row("/search?q=octopus", "TRY &quot;OCTOPUS&quot;", "COMMON NAME")}
  {_list_row("/search?q=Mola+mola", "TRY &quot;MOLA MOLA&quot;", "SCIENTIFIC NAME")}
  {_list_row("/search?q=seagrass", "TRY &quot;SEAGRASS&quot;", "COMMON NAME")}
</nav>
"""
    else:
        result_html = f"""
<p class="page-note">TYPE A COMMON OR SCIENTIFIC NAME, THEN ENTER. / FOCUSES THIS LINE.</p>
<nav class="rows" aria-label="Search suggestions" data-autoselect>
  {_list_row("/search?q=octopus", "OCTOPUS", "COMMON NAME")}
  {_list_row("/search?q=Mola+mola", "MOLA MOLA", "SCIENTIFIC NAME")}
  {_list_row("/search?q=shark", "SHARK", "COMMON NAME")}
  {_list_row("/search?q=seagrass", "SEAGRASS", "COMMON NAME")}
</nav>
<p class="fine">{stats.get('articles', 0):,} FILES INDEXED WITH SQLITE FTS5 / NO NETWORK</p>
"""
    body = f"""
<header class="page-head">
  <h1 class="page-title">**** SEARCH / FULL TEXT ****</h1>
  <form class="searchline" action="/search" method="get" role="search">
    <label class="sr-only" for="q">Search common or scientific names</label>
    <span class="search-quote">SEARCH&quot;</span>
    <input id="q" name="q" type="search" value="{esc(query)}" maxlength="120"
           autocomplete="off" spellcheck="false" placeholder="octopus / Mola mola"
           data-search-input{input_autofocus}>
    <span class="search-quote">&quot;,8,1</span>
    <button type="submit" class="search-go">ENTER</button>
  </form>
</header>
{result_html}
"""
    status = (
        f"{plural(len(results), 'MATCH', 'MATCHES')} / {query.upper()}"
        if query and results
        else ("NO MATCH." if query else "SEARCH READY.")
    )
    return layout(
        page_title="Search",
        body=body,
        status=status,
        meta=meta,
        stats=stats,
        page_class="search-page",
    )


def article_page(
    meta: dict[str, str],
    stats: dict[str, int],
    article: Any,
    groups: list[Any],
    related: list[Any],
    image: Any | None,
) -> str:
    primary = groups[0] if groups else None
    group_name = primary["name"] if primary else "UNCLASSIFIED"
    group_key = primary["key"] if primary else ""
    habitat = HABITAT_LABELS.get(article["habitat"], article["habitat"].upper())
    science = (
        f'<p class="sci-line"><em>{esc(article["scientific_name"])}</em></p>'
        if article["scientific_name"]
        else ""
    )
    status = STATUS_WORDS.get(article["status"], article["status"]) or "NOT RECORDED"
    facts = f"""
<dl class="facts" aria-label="At a glance">
  <div><dt>KIND</dt><dd>{esc(group_name)}</dd></div>
  <div><dt>WATER</dt><dd>{esc(habitat)}</dd></div>
  <div><dt>STATUS</dt><dd>{esc(status)}</dd></div>
</dl>
"""
    crumb_groups = "<span class=\"sep\">/</span>".join(
        f'<a href="/browse/{esc(group["key"])}">{esc(group["name"])}</a>'
        for group in groups
    ) or f"<span>{esc(group_name)}</span>"

    def dimension(value: Any) -> int | None:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None

    plate = ""
    if image:
        width = f' width="{dimension(image["width"])}"' if dimension(image["width"]) else ""
        height = f' height="{dimension(image["height"])}"' if dimension(image["height"]) else ""
        plate = f"""
<figure class="plate">
  <div class="plate-frame">
    <img src="/media/{esc(image['id'])}" alt="{esc(image['alt'])}"{width}{height} loading="lazy" decoding="async">
  </div>
  <figcaption>
    <span>{esc(image['credit'])}</span>
    <span class="sep">/</span>{external(image['license_url'], image['license'])}
    <span class="sep">/</span>{external(image['source_url'], 'SOURCE FILE')}
  </figcaption>
</figure>
"""
    related_rows = "".join(
        _list_row(
            article_href(row["title"]),
            row["title"],
            row["scientific_name"],
            meta_class="sci",
            swatch=row["image_id"] or "",
        )
        for row in related
    )
    if related_rows:
        related_block = f"""
<section class="linked" aria-labelledby="linked-title">
  <h2 id="linked-title" class="rule-head">LINKED FILES</h2>
  <nav class="rows" aria-label="Linked local articles">
    {related_rows}
  </nav>
</section>
"""
    else:
        related_block = f"""
<section class="linked">
  <h2 class="rule-head">LINKED FILES</h2>
  <p class="empty">NO LOCAL CROSS-LINKS IN THIS EDITION. TRY THE GROUP INDEX.</p>
  <nav class="rows" data-autoselect>
    {_list_row(f'/browse/{esc(group_key)}', f'BROWSE {esc(group_name)}', 'GROUP INDEX')}
  </nav>
</section>
"""
    source = external(article["source_url"], article["source_url"])
    body = f"""
<nav class="breadcrumb" aria-label="Breadcrumb">
  <a href="/browse">BROWSE</a><span class="sep">/</span>{crumb_groups}
</nav>
<header class="article-head">
  <h1 class="article-title">{esc(article['title'])}</h1>
  {science}
  {facts}
</header>
{plate}
<article class="prose">
{article['body']}
</article>
{related_block}
<footer class="attrib">
  <div class="dotrule" aria-hidden="true"></div>
  <dl>
    <div><dt>SOURCE</dt><dd>English Wikipedia, revision {esc(article['revision_id'] or 'unknown')} / {esc(date_only(article['revision_timestamp']))}</dd></div>
    <div><dt>TEXT LICENCE</dt><dd>{external(WIKIPEDIA_LICENSE_URL, WIKIPEDIA_LICENSE)}</dd></div>
    <div><dt>ORIGINAL</dt><dd class="source-url">{source}</dd></div>
    <div><dt>OFFLINE COPY</dt><dd>Contributors are recorded in the page history at the source link. This edition is not affiliated with the Wikimedia Foundation.</dd></div>
  </dl>
</footer>
"""
    return layout(
        page_title=article["title"],
        body=body,
        status=f"FILE LOADED / {article['word_count']:,} WORDS",
        meta=meta,
        stats=stats,
        page_class="article-page",
        page_swatch=article["image_id"] or "",
        description=article["summary"][:200] or f"{article['title']} in octoBBS.",
    )


def about(meta: dict[str, str], stats: dict[str, int], groups: list[Any]) -> str:
    group_names = ", ".join(group["name"] for group in groups)
    sample = meta.get("edition", "sample") == "sample"
    edition_note = meta.get("edition_note", "")
    built = meta.get("built_at", "")[:10]
    body = f"""
<header class="page-head">
  <h1 class="page-title">**** ABOUT / OCTOBBS ****</h1>
  <p class="loadline">LOAD"README",8,1</p>
</header>
<div class="prose about">
  <p><strong>octoBBS</strong> is a local-only encyclopedia of fish and marine life. It is one terminal on one computer: no accounts, no telemetry, no CDN, no remote fonts, no runtime network calls.</p>
  <p>{esc(edition_note)}</p>
  <h2 class="rule-head">THE EDITION</h2>
  <dl class="spec">
    <div><dt>EDITION</dt><dd>{esc(meta.get('edition_label', 'UNKNOWN'))}</dd></div>
    <div><dt>FILES</dt><dd>{stats.get('articles', 0):,} articles</dd></div>
    <div><dt>PLATES</dt><dd>{stats.get('images', 0):,} credited images</dd></div>
    <div><dt>ALIASES</dt><dd>{stats.get('redirects', 0):,} redirects</dd></div>
    <div><dt>BUILT</dt><dd>{esc(built)}</dd></div>
    <div><dt>SEARCH</dt><dd>SQLite FTS5, local database</dd></div>
    <div><dt>SERVER</dt><dd>Python standard library, 127.0.0.1 only</dd></div>
  </dl>
  <h2 class="rule-head">WHAT IS IN SCOPE</h2>
  <p>Fish, marine and freshwater; other marine animals; algae and seaweed; seagrasses. The full scope is defined in <code>scope.json</code> as a documented set of Wikipedia category roots with explicit exclusions for fisheries, fishkeeping, cuisine, people and lists.</p>
  <p class="fine">{esc(group_names)}</p>
  <h2 class="rule-head">SAMPLE VERSUS FULL IMPORT</h2>
  <p>{'This is the sample collection. It contains 42 real Wikipedia revisions chosen to show every group in the scope. It is clearly labelled SAMPLE throughout and is not the full collection.' if sample else 'This is a full local edition built from a Wikimedia dump. Its scope report and import plan remain in the data directory.'}</p>
  <p>Nothing is downloaded in the background. The full import needs a separate plan, an explicit approval, and about 26 GiB just for the compressed dump.</p>
  <h2 class="rule-head">KEYS AND MOUSE</h2>
  <div class="keygrid">
    <div><span>UP / DOWN</span><span>MOVE THE SELECTION BAR</span></div>
    <div><span>ENTER</span><span>OPEN THE SELECTED FILE</span></div>
    <div><span>ESC</span><span>GO BACK</span></div>
    <div><span>/</span><span>SEARCH</span></div>
    <div><span>MOUSE</span><span>HOVER TO SELECT, CLICK TO OPEN</span></div>
  </div>
  <h2 class="rule-head">DATA AND LICENCES</h2>
  <p>Article text comes from the English Wikipedia and is used under {external(WIKIPEDIA_LICENSE_URL, WIKIPEDIA_LICENSE)}. Each article records its revision, source link and licence. Images are included only when a free licence, an author credit and a source file page could all be preserved; each plate shows its own credit and licence. The VT323 font is used under the SIL Open Font License. The octoBBS code is MIT licensed.</p>
  <p><a href="/credits">OPEN THE IMAGE AND DATA CREDITS</a> / <a href="/static/fonts/OFL.txt">FONT LICENCE</a></p>
  <h2 class="rule-head">INSTALL AND IMPORT</h2>
  <p>Python 3 with SQLite FTS5 is the only requirement. From this folder:</p>
  <pre class="code">python3 octobbs.py serve --open
python3 octobbs.py sample
python3 octobbs.py plan
python3 octobbs.py import --approve</pre>
  <p>The last command is deliberately gated: review the plan first. See <code>README.md</code> and <code>SCOPE.md</code> for Q4OS and macOS instructions, exact counts and disk estimates.</p>
  <p class="fine">VERSION {esc(__version__)} / DATABASE {esc(meta.get('schema_version', '1'))} / {esc(meta.get('source', 'LOCAL'))}</p>
</div>
"""
    return layout(
        page_title="About",
        body=body,
        status="OFFLINE / NO NETWORK",
        meta=meta,
        stats=stats,
        page_class="about-page",
    )


def credits_page(
    meta: dict[str, str],
    stats: dict[str, int],
    images: list[Any],
    total: int,
    page: int,
    page_size: int,
) -> str:
    pages = max(1, (total + page_size - 1) // page_size)
    items = []
    for image in images:
        article_title = image["article_title"] or "UNATTACHED IMAGE"
        items.append(
            f"""
<li class="credit-item">
  <div class="credit-top">
    <a href="{esc(article_href(article_title)) if image['article_title'] else '/credits'}">{esc(article_title)}</a>
    <span class="leader" aria-hidden="true"></span>
    <span>{esc(image['license'])}</span>
  </div>
  <p class="credit-detail">{esc(image['credit'])} / {external(image['license_url'], 'LICENCE')} / {external(image['source_url'], 'FILE PAGE')}</p>
</li>
"""
        )
    pager = []
    if page > 1:
        pager.append(_list_row(f"/credits?page={page-1}", "<< PREV", f"PAGE {page-1}"))
    if page < pages:
        pager.append(_list_row(f"/credits?page={page+1}", "NEXT >>", f"PAGE {page+1}"))
    body = f"""
<header class="page-head">
  <h1 class="page-title">**** CREDITS / {total} PLATES ****</h1>
  <p class="loadline">LOAD"CREDITS",8,1</p>
  <p class="page-note">EVERY LOCAL IMAGE KEEPS ITS AUTHOR, LICENCE AND SOURCE FILE PAGE.</p>
</header>
<div class="notice">
  <p>Article text: English Wikipedia, {external(WIKIPEDIA_LICENSE_URL, WIKIPEDIA_LICENSE)}. Each article footer carries its revision and source link.</p>
  <p>Images below are stored locally. Their licences are separate from the article text; follow the file page for the authoritative record. Source links open Wikimedia when online; octoBBS never fetches them itself.</p>
  <p>octoBBS is not affiliated with the Wikimedia Foundation.</p>
</div>
<ul class="credits-list">
  {''.join(items)}
</ul>
<div class="pager-line"><span>PAGE {page} OF {pages}</span><span>{total:,} PLATES</span></div>
<nav class="rows pager" aria-label="Credits pagination">{''.join(pager)}</nav>
"""
    return layout(
        page_title="Credits",
        body=body,
        status=f"{total} PLATES / CREDITS",
        meta=meta,
        stats=stats,
        page_class="credits-page",
    )


def not_found(meta: dict[str, str], stats: dict[str, int]) -> str:
    body = f"""
<section class="notfound" data-autoselect>
  <h1 class="star-title">**** SYSTEM / 404 ****</h1>
  <p class="loadline">LOAD"NOT FOUND",8,1</p>
  <p class="notfound-line">?FILE NOT FOUND</p>
  <p class="page-note">THE LINK IS NOT IN THIS OFFLINE EDITION.</p>
  <nav class="menu" aria-label="Recovery">
    {_menu_row("/", fish_svg(), "HOME", tone="butter", selected=True)}
    {_menu_row("/browse", fish_svg(), "BROWSE", tone="gold")}
    {_menu_row("/search", search_svg(), "SEARCH", tone="salmon")}
  </nav>
</section>
"""
    return layout(
        page_title="Not found",
        body=body,
        status="FILE NOT FOUND",
        meta=meta,
        stats=stats,
        page_class="notfound-page",
    )


def empty_library() -> str:
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>octoBBS / no database</title><link rel="stylesheet" href="/static/styles.css?v=1.0.8"></head>
<body><div class="stage"><div class="bezel"><div class="screen"><div class="screen-content">
<div class="screen-scroll" data-scroll>
<main id="main" class="home-page"><section class="home"><h1 class="star-title">**** OCTOBBS V1 ****</h1>
<p class="loadline">LOAD"MARINE LIFE",8,1</p><p class="notfound-line">?NO DATABASE.</p>
<p class="page-note">Build the sample first:</p><pre class="code">python3 octobbs.py sample</pre>
</section></main></div></div></div></div></div></body></html>"""
