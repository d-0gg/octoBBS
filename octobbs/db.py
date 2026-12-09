"""SQLite storage: schema, importer writes, and read-only queries."""

from __future__ import annotations

import html
import os
import re
import sqlite3
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import WIKIPEDIA_LICENSE
from .taxonomy import GROUP_BY_KEY, GROUPS

SCHEMA = """
PRAGMA journal_mode = DELETE;
PRAGMA synchronous = OFF;
PRAGMA temp_store = MEMORY;

CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE groups (
  key TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  blurb TEXT NOT NULL,
  sort INTEGER NOT NULL
);

CREATE TABLE articles (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL UNIQUE,
  scientific_name TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL,
  plain TEXT NOT NULL,
  group_key TEXT NOT NULL,
  habitat TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL,
  revision_id INTEGER,
  revision_timestamp TEXT,
  license TEXT NOT NULL,
  image_id TEXT,
  word_count INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_articles_title_nocase ON articles(title COLLATE NOCASE);
CREATE INDEX idx_articles_group ON articles(group_key);

CREATE TABLE article_groups (
  article_id INTEGER NOT NULL,
  group_key TEXT NOT NULL,
  PRIMARY KEY (article_id, group_key)
);
CREATE INDEX idx_article_groups_group ON article_groups(group_key, article_id);

CREATE TABLE links (
  id INTEGER PRIMARY KEY,
  from_id INTEGER NOT NULL,
  ord INTEGER NOT NULL,
  target_title TEXT NOT NULL,
  label TEXT NOT NULL,
  target_id INTEGER,
  UNIQUE (from_id, ord)
);
CREATE INDEX idx_links_from ON links(from_id, ord);
CREATE INDEX idx_links_target ON links(target_id);

CREATE TABLE redirects (
  from_title TEXT PRIMARY KEY,
  to_title TEXT NOT NULL,
  to_id INTEGER
);
CREATE INDEX idx_redirects_to ON redirects(to_id);

CREATE TABLE images (
  id TEXT PRIMARY KEY,
  filename TEXT NOT NULL,
  mime TEXT NOT NULL,
  credit TEXT NOT NULL,
  license TEXT NOT NULL,
  license_url TEXT NOT NULL,
  source_url TEXT NOT NULL,
  alt TEXT NOT NULL,
  width INTEGER,
  height INTEGER
);

CREATE VIRTUAL TABLE articles_fts USING fts5(
  title,
  aliases,
  scientific,
  plain,
  tokenize = 'porter unicode61 remove_diacritics 2'
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.replace("_", " ")).strip().casefold()


def article_href(title: str) -> str:
    return "/article/" + urllib.parse.quote(title.replace(" ", "_"), safe="")


def _connect_write(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    for index, group in enumerate(GROUPS):
        conn.execute(
            "INSERT INTO groups(key, name, blurb, sort) VALUES (?, ?, ?, ?)",
            (group["key"], group["name"], group["blurb"], index),
        )
    return conn


class Builder:
    """Write one database atomically, resolving redirects and links at the end."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.tmp = self.path.with_name(self.path.name + ".building")
        for leftover in (self.tmp, Path(str(self.tmp) + "-wal"), Path(str(self.tmp) + "-shm")):
            if leftover.exists():
                leftover.unlink()
        self.conn = _connect_write(self.tmp)
        self.titles: dict[str, int] = {}
        self.ids: set[int] = set()
        self.redirects: list[tuple[str, str]] = []
        self.articles_added = 0
        self.duplicates_skipped = 0
        self.redirects_added = 0
        self.links_resolved = 0
        self.links_total = 0
        self.images_added = 0
        self._pending_articles: list[tuple[Any, ...]] = []
        self._pending_groups: list[tuple[Any, ...]] = []
        self._pending_links: list[tuple[Any, ...]] = []

    def add_article(self, record: dict[str, Any]) -> bool:
        page_id = int(record["pageid"])
        title = record["title"].strip()
        key = normalize_title(title)
        if page_id in self.ids or key in self.titles:
            self.duplicates_skipped += 1
            return False
        group = record.get("group") or "other-invertebrates"
        if group not in GROUP_BY_KEY:
            group = "other-invertebrates"
        now = utc_now()
        self._pending_articles.append(
            (
                page_id,
                title,
                record.get("scientific_name", ""),
                record.get("summary", ""),
                record["body"],
                record.get("plain", ""),
                group,
                record.get("habitat", "unknown"),
                record.get("status", ""),
                record["source_url"],
                record.get("revision_id"),
                record.get("revision_timestamp"),
                record.get("license", WIKIPEDIA_LICENSE),
                record.get("image_id"),
                len(record.get("plain", "").split()),
                now,
            )
        )
        for group_key in record.get("groups") or [group]:
            if group_key in GROUP_BY_KEY:
                self._pending_groups.append((page_id, group_key))
        for link in record.get("links", []):
            self._pending_links.append(
                (page_id, int(link["ord"]), link["target"], link["label"])
            )
        self.ids.add(page_id)
        self.titles[key] = page_id
        self.articles_added += 1
        if len(self._pending_articles) >= 500:
            self._flush()
        return True

    def _flush(self) -> None:
        if self._pending_articles:
            self.conn.executemany(
                """INSERT INTO articles
                   (id, title, scientific_name, summary, body, plain, group_key, habitat,
                    status, source_url, revision_id, revision_timestamp, license, image_id,
                    word_count, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                self._pending_articles,
            )
            self._pending_articles.clear()
        if self._pending_groups:
            self.conn.executemany(
                "INSERT OR IGNORE INTO article_groups(article_id, group_key) VALUES (?,?)",
                self._pending_groups,
            )
            self._pending_groups.clear()
        if self._pending_links:
            self.conn.executemany(
                "INSERT OR IGNORE INTO links(from_id, ord, target_title, label) VALUES (?,?,?,?)",
                self._pending_links,
            )
            self._pending_links.clear()
        self.conn.commit()

    def flush(self) -> None:
        self._flush()

    def add_redirect(self, from_title: str, to_title: str) -> None:
        from_title = from_title.strip()
        to_title = to_title.strip()
        if not from_title or not to_title:
            return
        if normalize_title(from_title) == normalize_title(to_title):
            return
        self.redirects.append((from_title, to_title))

    def add_image(self, image: dict[str, Any]) -> None:
        self.conn.execute(
            """INSERT OR REPLACE INTO images
               (id, filename, mime, credit, license, license_url, source_url, alt, width, height)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                image["id"],
                image["filename"],
                image["mime"],
                image["credit"],
                image["license"],
                image["license_url"],
                image["source_url"],
                image.get("alt", ""),
                image.get("width"),
                image.get("height"),
            ),
        )
        self.images_added += 1

    def set_image(self, article_id: int, image_id: str) -> None:
        self.conn.execute(
            "UPDATE articles SET image_id = ? WHERE id = ?", (image_id, article_id)
        )

    def _resolve(self, title: str, redirect_map: dict[str, str], depth: int = 0) -> int | None:
        if depth > 6:
            return None
        key = normalize_title(title)
        if key in self.titles:
            return self.titles[key]
        target = redirect_map.get(key)
        if target:
            return self._resolve(target, redirect_map, depth + 1)
        return None

    def finalize(self, meta: dict[str, str]) -> dict[str, int]:
        self._flush()
        redirect_map: dict[str, str] = {}
        redirect_rows: list[tuple[str, str, int | None]] = []
        for from_title, to_title in self.redirects:
            key = normalize_title(from_title)
            if key in self.titles or key in redirect_map:
                continue
            redirect_map[key] = to_title
            redirect_rows.append((from_title, to_title, None))
        self.conn.executemany(
            "INSERT OR IGNORE INTO redirects(from_title, to_title, to_id) VALUES (?,?,?)",
            redirect_rows,
        )

        # Resolve redirect chains to a local article id where possible.
        for row in self.conn.execute("SELECT from_title, to_title FROM redirects"):
            target_id = self._resolve(row["to_title"], redirect_map)
            if target_id is not None:
                self.conn.execute(
                    "UPDATE redirects SET to_id = ? WHERE from_title = ?",
                    (target_id, row["from_title"]),
                )
        self.conn.commit()
        self.redirects_added = self.conn.execute(
            "SELECT COUNT(*) AS n FROM redirects"
        ).fetchone()["n"]

        # Aliases come from redirects that resolve to each article.
        aliases: dict[int, list[str]] = {}
        for row in self.conn.execute(
            "SELECT from_title, to_id FROM redirects WHERE to_id IS NOT NULL"
        ):
            aliases.setdefault(row["to_id"], []).append(row["from_title"])

        # Resolve every stored link, then put anchors into the saved body.
        unresolved = 0
        updates: list[tuple[int | None, int]] = []
        for row in self.conn.execute("SELECT id, target_title FROM links"):
            target_id = self._resolve(row["target_title"], redirect_map)
            updates.append((target_id, row["id"]))
            self.links_total += 1
            if target_id is None:
                unresolved += 1
            else:
                self.links_resolved += 1
            if len(updates) >= 5000:
                self.conn.executemany("UPDATE links SET target_id=? WHERE id=?", updates)
                updates.clear()
        if updates:
            self.conn.executemany("UPDATE links SET target_id=? WHERE id=?", updates)
        self.conn.commit()

        remaining = self.conn.execute(
            "SELECT COUNT(*) AS n FROM articles WHERE body LIKE ?", ("%\x02L%",)
        ).fetchone()["n"]
        if remaining:
            for row in self.conn.execute("SELECT id, body FROM articles"):
                replacements: dict[str, str] = {}
                for link in self.conn.execute(
                    """SELECT l.ord, l.label, l.target_id, a.title AS target_title
                       FROM links l LEFT JOIN articles a ON a.id = l.target_id
                       WHERE l.from_id = ? ORDER BY l.ord""",
                    (row["id"],),
                ):
                    label = html.escape(link["label"], quote=False)
                    if link["target_id"] is not None and link["target_id"] != row["id"]:
                        href = article_href(link["target_title"])
                        anchor = f'<a class="ilink" href="{href}">{label}</a>'
                    elif link["target_id"] is None:
                        anchor = (
                            '<span class="offsite" title="Not in this offline edition">'
                            + label
                            + "</span>"
                        )
                    else:
                        anchor = label
                    replacements[f"\x02L{link['ord']}\x03"] = anchor

                body = row["body"]
                if replacements:
                    body = re.sub(
                        r"\x02L(\d+)\x03",
                        lambda m: replacements.get(m.group(0), ""),
                        body,
                    )
                self.conn.execute(
                    "UPDATE articles SET body = ? WHERE id = ?", (body, row["id"])
                )
            self.conn.commit()

        # FTS rows are written last because they include redirect aliases.  Stream
        # them: a full import must not hold every article's plain text in memory.
        for row in self.conn.execute(
            "SELECT id, title, scientific_name, plain FROM articles"
        ):
            self.conn.execute(
                "INSERT INTO articles_fts(rowid, title, aliases, scientific, plain) VALUES (?,?,?,?,?)",
                (
                    row["id"],
                    row["title"],
                    " ".join(aliases.get(row["id"], [])),
                    row["scientific_name"],
                    row["plain"],
                ),
            )
        self.conn.execute("INSERT INTO articles_fts(articles_fts) VALUES('optimize')")

        meta = dict(meta)
        meta.update(
            {
                "schema_version": "1",
                "built_at": utc_now(),
                "article_count": str(self.articles_added),
                "group_count": str(
                    self.conn.execute("SELECT COUNT(*) AS n FROM groups").fetchone()["n"]
                ),
                "redirect_count": str(self.redirects_added),
                "image_count": str(self.images_added),
                "link_count": str(self.links_total),
                "links_resolved": str(self.links_resolved),
                "duplicates_skipped": str(self.duplicates_skipped),
            }
        )
        for key, value in meta.items():
            self.conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, str(value))
            )
        self.conn.commit()
        self.conn.execute("ANALYZE")
        self.conn.execute("VACUUM")
        self.conn.close()
        os.replace(self.tmp, self.path)
        return {
            "articles": self.articles_added,
            "redirects": self.redirects_added,
            "links": self.links_total,
            "links_resolved": self.links_resolved,
            "images": self.images_added,
            "duplicates": self.duplicates_skipped,
        }


def _readonly_uri(resolved: Path) -> str:
    """A SQLite URI with mode=ro. Windows drive letters need file:///C:/... ."""
    posix = resolved.as_posix()
    prefix = "file:///" if len(posix) > 1 and posix[1] == ":" else "file:"
    return prefix + urllib.parse.quote(posix, safe="/:") + "?mode=ro"


def open_readonly(path: str | Path) -> sqlite3.Connection:
    resolved = Path(path).expanduser().resolve()
    if resolved.exists():
        try:
            conn = sqlite3.connect(_readonly_uri(resolved), uri=True, timeout=10)
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON")
            return conn
        except sqlite3.Error:
            # Some file systems and shells reject URI file names. Open the plain
            # path instead; query_only still stops every write from this code.
            pass
    if not resolved.is_file():
        raise FileNotFoundError(f"no database at {resolved}")
    conn = sqlite3.connect(str(resolved), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def meta(conn: sqlite3.Connection) -> dict[str, str]:
    return {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta")}


def stats(conn: sqlite3.Connection) -> dict[str, int]:
    def count(table: str) -> int:
        try:
            return int(conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"])
        except sqlite3.DatabaseError:
            return 0

    return {
        "articles": count("articles"),
        "groups": count("groups"),
        "redirects": count("redirects"),
        "images": count("images"),
    }


def groups_with_counts(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """SELECT g.key, g.name, g.blurb,
                      COUNT(DISTINCT ag.article_id) AS n
               FROM groups g
               LEFT JOIN article_groups ag ON ag.group_key = g.key
               GROUP BY g.key
               ORDER BY g.sort"""
        )
    )


def group_exists(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT key, name, blurb FROM groups WHERE key = ?", (key,)
    ).fetchone()


def group_articles(
    conn: sqlite3.Connection, key: str, limit: int, offset: int
) -> tuple[list[sqlite3.Row], int]:
    total = int(
        conn.execute(
            "SELECT COUNT(*) AS n FROM article_groups WHERE group_key = ?", (key,)
        ).fetchone()["n"]
    )
    rows = list(
        conn.execute(
            """SELECT a.id, a.title, a.scientific_name, a.habitat, a.image_id
               FROM article_groups ag JOIN articles a ON a.id = ag.article_id
               WHERE ag.group_key = ?
               ORDER BY a.title COLLATE NOCASE
               LIMIT ? OFFSET ?""",
            (key, limit, offset),
        )
    )
    return rows, total


def _fts_query(query: str) -> str | None:
    tokens = re.findall(r"[0-9A-Za-z\u00C0-\u024F][0-9A-Za-z\u00C0-\u024F'\-]*", query)
    tokens = [token.strip("'-") for token in tokens]
    tokens = [token for token in tokens if token][:12]
    if not tokens:
        return None
    seen: list[str] = []
    for token in tokens:
        if token.casefold() not in {t.casefold() for t in seen}:
            seen.append(token)
    return " ".join('"' + token.replace('"', "") + '"*' for token in seen)


def search(conn: sqlite3.Connection, query: str, limit: int = 60) -> list[dict[str, Any]]:
    match = _fts_query(query)
    if not match:
        return []
    rows = conn.execute(
        """SELECT a.id, a.title, a.scientific_name, a.group_key, a.habitat, a.image_id,
                  snippet(articles_fts, 3, char(2), char(3), '...', 26) AS snip
           FROM articles_fts JOIN articles a ON a.id = articles_fts.rowid
           WHERE articles_fts MATCH ?
           ORDER BY bm25(articles_fts, 12.0, 6.0, 9.0, 1.0)
           LIMIT ?""",
        (match, limit),
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        snippet = html.escape(row["snip"] or "", quote=False)
        snippet = snippet.replace("\x02", "<mark>").replace("\x03", "</mark>")
        out.append(
            {
                "id": row["id"],
                "title": row["title"],
                "scientific_name": row["scientific_name"],
                "group_key": row["group_key"],
                "habitat": row["habitat"],
                "image_id": row["image_id"],
                "snippet": snippet,
            }
        )
    return out


def article_by_title(conn: sqlite3.Connection, title: str) -> sqlite3.Row | None:
    title = title.replace("_", " ").strip()
    if not title:
        return None
    row = conn.execute(
        "SELECT * FROM articles WHERE title = ? COLLATE NOCASE", (title,)
    ).fetchone()
    if row:
        return row
    redirect = conn.execute(
        "SELECT to_id FROM redirects WHERE from_title = ? COLLATE NOCASE", (title,)
    ).fetchone()
    if redirect and redirect["to_id"] is not None:
        return conn.execute(
            "SELECT * FROM articles WHERE id = ?", (redirect["to_id"],)
        ).fetchone()
    return None


def article_groups(conn: sqlite3.Connection, article_id: int) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """SELECT g.key, g.name FROM article_groups ag
               JOIN groups g ON g.key = ag.group_key
               WHERE ag.article_id = ? ORDER BY g.sort""",
            (article_id,),
        )
    )


def related_links(
    conn: sqlite3.Connection, article_id: int, limit: int = 40
) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """SELECT DISTINCT a.id, a.title, a.scientific_name, a.image_id
               FROM links l JOIN articles a ON a.id = l.target_id
               WHERE l.from_id = ? AND l.target_id <> ?
               ORDER BY a.title COLLATE NOCASE
               LIMIT ?""",
            (article_id, article_id, limit),
        )
    )


def image_for(conn: sqlite3.Connection, image_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()


def credits(
    conn: sqlite3.Connection, limit: int = 50, offset: int = 0
) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """SELECT i.*, a.title AS article_title
               FROM images i LEFT JOIN articles a ON a.image_id = i.id
               ORDER BY a.title COLLATE NOCASE
               LIMIT ? OFFSET ?""",
            (limit, offset),
        )
    )


def credits_count(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) AS n FROM images").fetchone()["n"])
