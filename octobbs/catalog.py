"""The catalogue: a plain-text list of every article this edition wants.

The database holds only what has already been downloaded.  ``data/catalog.txt``
holds the whole plan, one English Wikipedia title per line, so the collection
can be read, edited, sorted and diffed without touching SQLite.

Blank lines and lines starting with ``#`` are ignored, so the file can carry
notes.  Nothing in it is fetched until the user asks for one title:

    python3 octobbs.py fetch "Ocean sunfish"
    python3 octobbs.py fetch --next
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

HEADER = """\
# octoBBS catalogue: one English Wikipedia article title per line.
# Blank lines and lines starting with # are ignored.
# Nothing here is downloaded until you ask, one title at a time:
#     python3 octobbs.py fetch "Ocean sunfish"
#     python3 octobbs.py fetch --next          (first title not downloaded yet)
"""

_cache: dict[Path, tuple[float, int, list[str]]] = {}


def read(path: str | Path) -> list[str]:
    """Titles from the catalogue, in file order, without notes."""
    path = Path(path)
    try:
        stat = path.stat()
    except FileNotFoundError:
        return []
    cached = _cache.get(path)
    if cached and cached[0] == stat.st_mtime and cached[1] == stat.st_size:
        return list(cached[2])
    titles: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            titles.append(line)
    _cache[path] = (stat.st_mtime, stat.st_size, titles)
    return list(titles)


def _key(title: str) -> str:
    return " ".join(title.replace("_", " ").split()).casefold()


def write(path: str | Path, titles: list[str]) -> None:
    """Write a fresh catalogue, keeping first-seen order and dropping repeats."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    lines: list[str] = []
    for title in titles:
        title = " ".join(title.replace("_", " ").split())
        if not title or _key(title) in seen:
            continue
        seen.add(_key(title))
        lines.append(title)
    path.write_text(HEADER + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    _cache.pop(path, None)


def append(path: str | Path, title: str) -> bool:
    """Add one title to the end of the catalogue; False when it is already there."""
    title = " ".join(title.replace("_", " ").split())
    if not title or _key(title) in {_key(existing) for existing in read(path)}:
        return False
    path = Path(path)
    if not path.exists():
        write(path, [title])
        return True
    with path.open("a", encoding="utf-8") as handle:
        if path.read_text(encoding="utf-8").endswith("\n"):
            handle.write(title + "\n")
        else:
            handle.write("\n" + title + "\n")
    _cache.pop(path, None)
    return True


def db_titles(conn: sqlite3.Connection) -> list[str]:
    return [row["title"] for row in conn.execute("SELECT title FROM articles ORDER BY id")]


def seed(path: str | Path, conn: sqlite3.Connection) -> int:
    """Create the catalogue from the database, or append what it is missing.

    This is the "initial number loaded in": the first run writes one line per
    article already in the edition, so the count starts at what is on disk.
    """
    path = Path(path)
    known = {_key(title) for title in read(path)}
    fresh = [title for title in db_titles(conn) if _key(title) not in known]
    if not path.exists():
        write(path, fresh)
        return len(fresh)
    for title in fresh:
        append(path, title)
    return len(fresh)


def summary(path: str | Path, loaded: int) -> dict[str, int]:
    total = len(read(path))
    return {"total": total, "loaded": loaded, "pending": max(0, total - loaded)}


def pending(path: str | Path, conn: sqlite3.Connection) -> list[str]:
    have = {_key(title) for title in db_titles(conn)}
    return [title for title in read(path) if _key(title) not in have]
