"""On-demand fetching: download one Wikipedia article per user request.

The served app never imports this module.  Only ``octobbs.py fetch`` does, and
only when the user names a title (or asks for the next pending one).  Reading,
browsing and search stay fully offline; this is the single door to the network,
and it opens for exactly one article each time.
"""

from __future__ import annotations

import html
import re
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

from . import WIKIPEDIA_LICENSE
from .db import article_href, normalize_title, utc_now
from .importers import api_get, fetch_image_info, save_image
from .taxonomy import classify
from .wikitext import parse_article

OFFSITE = '<span class="offsite" title="Not in this offline edition">'
PLACEHOLDER = re.compile(r"\x02L(\d+)\x03")


def _canonical(title: str, query: dict[str, Any]) -> str:
    normalized = {entry["from"]: entry["to"] for entry in query.get("normalized", [])}
    redirects = {entry["from"]: entry["to"] for entry in query.get("redirects", [])}
    title = normalized.get(title, title)
    for _ in range(6):
        if title not in redirects:
            break
        title = redirects[title]
    return title


def _page(title: str) -> dict[str, Any]:
    data = api_get(
        {
            "action": "query",
            "prop": "revisions|pageimages|redirects|info",
            "rvprop": "content|ids|timestamp",
            "rvslots": "main",
            "piprop": "thumbnail|name",
            "pithumbsize": "640",
            "pilicense": "free",
            "redirects": "1",
            "titles": title,
        }
    )
    query = data.get("query", {})
    for page in query.get("pages", []):
        if "missing" in page or not page.get("revisions"):
            raise RuntimeError(f'"{title}" is not an article on English Wikipedia.')
        return {**page, "_canonical": _canonical(title, query)}
    raise RuntimeError(f'"{title}" is not an article on English Wikipedia.')


def _target_id(conn: sqlite3.Connection, title: str) -> int | None:
    """Local article id for a link target, following redirects already stored."""
    for _ in range(6):
        row = conn.execute(
            "SELECT id FROM articles WHERE title = ? COLLATE NOCASE", (title,)
        ).fetchone()
        if row:
            return int(row["id"])
        hop = conn.execute(
            "SELECT to_title, to_id FROM redirects WHERE from_title = ? COLLATE NOCASE",
            (title,),
        ).fetchone()
        if not hop:
            return None
        if hop["to_id"]:
            return int(hop["to_id"])
        title = hop["to_title"]
    return None


def _relink(conn: sqlite3.Connection, title: str, target_id: int) -> int:
    """Turn earlier off-site mentions of a newly downloaded title into links."""
    rows = conn.execute(
        """SELECT l.id AS link_id, l.from_id, l.label, a.body, a.title AS from_title
           FROM links l JOIN articles a ON a.id = l.from_id
           WHERE l.target_id IS NULL AND l.target_title = ? COLLATE NOCASE""",
        (title,),
    ).fetchall()
    changed = 0
    for row in rows:
        label = html.escape(row["label"], quote=False)
        href = article_href(title)
        body = row["body"].replace(
            f"{OFFSITE}{label}</span>", f'<a class="ilink" href="{href}">{label}</a>'
        )
        conn.execute("UPDATE links SET target_id = ? WHERE id = ?", (target_id, row["link_id"]))
        conn.execute("UPDATE articles SET body = ? WHERE id = ?", (body, row["from_id"]))
        changed += 1
    return changed


def fetch_one(
    db_path: str | Path,
    media_dir: str | Path,
    title: str,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Download, parse and store one article.  Returns a summary of what changed."""
    db_path = Path(db_path)
    if not db_path.exists():
        raise RuntimeError(f"no database at {db_path}")
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        page = _page(title)
        canonical: str = page["_canonical"]
        page_id = int(page["pageid"])
        existing = conn.execute(
            "SELECT title FROM articles WHERE id = ? OR title = ? COLLATE NOCASE",
            (page_id, canonical),
        ).fetchone()
        if existing and not force:
            return {
                "title": existing["title"],
                "skipped": True,
                "reason": "already in the database",
            }

        revision = page["revisions"][0]
        wikitext = (
            revision.get("slots", {}).get("main", {}).get("content")
            or revision.get("content")
            or ""
        )
        if not wikitext:
            raise RuntimeError(f'"{canonical}" has no article text.')

        article = parse_article(wikitext, canonical)
        classified = classify(
            canonical,
            article["categories"],
            article["taxobox"],
            article["plain"][:900],
        )
        group = classified["group"]
        links = article["links"]
        source_url = (
            "https://en.wikipedia.org/wiki/"
            + urllib.parse.quote(canonical.replace(" ", "_"), safe="")
        )

        image_id = None
        image_name = (page.get("pageimage") or "").replace("_", " ")
        if image_name:
            meta = fetch_image_info([image_name]).get(image_name)
            if meta:
                image = save_image(meta, media_dir, f"{canonical} image")
                if image:
                    image_id = image["id"]
                    conn.execute(
                        """INSERT OR REPLACE INTO images
                           (id, filename, mime, credit, license, license_url, source_url,
                            alt, width, height)
                           VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (
                            image["id"],
                            image["filename"],
                            image["mime"],
                            image["credit"],
                            image["license"],
                            image["license_url"],
                            image["source_url"],
                            image["alt"],
                            image.get("width"),
                            image.get("height"),
                        ),
                    )

        replacements: dict[str, str] = {}
        resolved = 0
        for link in links:
            target_id = _target_id(conn, link["target"])
            if target_id == page_id:
                target_id = None
            if target_id is not None:
                resolved += 1
            conn.execute(
                """INSERT OR REPLACE INTO links
                   (from_id, ord, target_title, label, target_id) VALUES (?,?,?,?,?)""",
                (page_id, link["ord"], link["target"], link["label"], target_id),
            )
            label = html.escape(link["label"], quote=False)
            if target_id is not None:
                row = conn.execute(
                    "SELECT title FROM articles WHERE id = ?", (target_id,)
                ).fetchone()
                anchor = (
                    f'<a class="ilink" href="{article_href(row["title"])}">{label}</a>'
                )
            else:
                anchor = f"{OFFSITE}{label}</span>"
            replacements[f"\x02L{link['ord']}\x03"] = anchor

        body = PLACEHOLDER.sub(lambda m: replacements.get(m.group(0), ""), article["body"])
        conn.execute(
            """INSERT OR REPLACE INTO articles
               (id, title, scientific_name, summary, body, plain, group_key, habitat,
                status, source_url, revision_id, revision_timestamp, license, image_id,
                word_count, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                page_id,
                canonical,
                article["scientific_name"],
                article["summary"],
                body,
                article["plain"],
                group,
                classified["habitat"],
                article.get("status", ""),
                source_url,
                revision.get("revid"),
                revision.get("timestamp"),
                WIKIPEDIA_LICENSE,
                image_id,
                len(article["plain"].split()),
                utc_now(),
            ),
        )
        conn.execute("DELETE FROM article_groups WHERE article_id = ?", (page_id,))
        for group_key in classified["groups"]:
            conn.execute(
                "INSERT OR IGNORE INTO article_groups(article_id, group_key) VALUES (?, ?)",
                (page_id, group_key),
            )

        aliases = {canonical}
        if normalize_title(canonical) != normalize_title(title):
            aliases.add(title)
        for redirect in page.get("redirects", []) or []:
            name = (redirect.get("title") or "").strip()
            if name:
                aliases.add(name)
                conn.execute(
                    """INSERT OR REPLACE INTO redirects(from_title, to_title, to_id)
                       VALUES (?,?,?)""",
                    (name, canonical, page_id),
                )
        conn.execute(
            "UPDATE redirects SET to_id = ? WHERE to_title = ? COLLATE NOCASE AND to_id IS NULL",
            (page_id, canonical),
        )

        relinked = 0
        for alias in aliases:
            relinked += _relink(conn, alias, page_id)
            relinked += _relink(conn, alias.replace("_", " "), page_id)

        conn.execute("DELETE FROM articles_fts WHERE rowid = ?", (page_id,))
        conn.execute(
            "INSERT INTO articles_fts(rowid, title, aliases, scientific, plain) VALUES (?,?,?,?,?)",
            (
                page_id,
                canonical,
                " ".join(sorted(alias for alias in aliases if alias != canonical)),
                article["scientific_name"],
                article["plain"],
            ),
        )

        counts = {
            "articles": conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0],
            "redirects": conn.execute("SELECT COUNT(*) FROM redirects").fetchone()[0],
            "images": conn.execute("SELECT COUNT(*) FROM images").fetchone()[0],
        }
        for key, value in (
            ("article_count", counts["articles"]),
            ("redirect_count", counts["redirects"]),
            ("image_count", counts["images"]),
            ("last_fetch", canonical),
            ("last_fetch_at", utc_now()),
        ):
            conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, str(value)))
        conn.commit()

        return {
            "title": canonical,
            "requested": title,
            "id": page_id,
            "words": len(article["plain"].split()),
            "links": len(links),
            "links_resolved": resolved,
            "relinked": relinked,
            "image": image_id is not None,
            "aliases": len(aliases) - 1,
            **counts,
        }
    finally:
        conn.close()
