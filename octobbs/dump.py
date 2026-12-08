"""Full English Wikipedia dump importer.

The import has three explicit phases:

1. scope pass: stream the pages-articles dump once and build a temporary
   category graph;
2. breadth-first traversal of the documented roots, producing the exact
   article list and a scope report;
3. article pass: stream the dump again, parse only selected articles, resolve
   redirects and cross-links, then build the SQLite FTS5 database.

Nothing is downloaded until the caller passes --approve after reviewing the
plan.  The served app never imports this module.
"""

from __future__ import annotations

import bz2
import json
import re
import shutil
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from . import WIKIPEDIA_LICENSE, WIKIPEDIA_LICENSE_URL
from .db import Builder, normalize_title
from .importers import (
    UA,
    api_get,
    fetch_image_info,
    save_image,
)
from .taxonomy import classify
from .wikitext import extract_categories, parse_article

DEFAULT_SCOPE = Path("scope.json")
DEFAULT_DUMP = Path("data/dumps/enwiki-latest-pages-articles.xml.bz2")
DEFAULT_DB = Path("data/octobbs.db")
DEFAULT_MEDIA = Path("data/media")
DEFAULT_WORK_DB = Path("data/scope-work.sqlite")
DEFAULT_PLAN = Path("data/import-plan.json")
DEFAULT_SCOPE_REPORT = Path("data/scope-report.json")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def human_bytes(value: float | int) -> str:
    value = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} TiB"


def load_scope(path: str | Path = DEFAULT_SCOPE) -> dict[str, Any]:
    scope = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in (
        "roots",
        "exclude_category_patterns",
        "exclude_title_patterns",
        "disambiguation_markers",
    ):
        if key not in scope:
            raise ValueError(f"scope file is missing {key!r}")
    return scope


def dump_head(url: str) -> tuple[int | None, str | None]:
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            length = response.headers.get("Content-Length")
            return (int(length) if length else None), response.headers.get("Last-Modified")
    except (urllib.error.URLError, TimeoutError, ValueError):
        return None, None


def scope_plan(
    scope: dict[str, Any],
    images: str,
    max_images: int,
    plan_path: str | Path = DEFAULT_PLAN,
) -> dict[str, Any]:
    url = scope["dump"]["url"]
    dump_bytes, modified = dump_head(url)
    if dump_bytes is None:
        dump_bytes = int(scope["dump"].get("bytes") or 0)
        modified = scope["dump"].get("last_modified")
    articles = scope.get("estimated_articles", {})
    low = int(articles.get("low", 45000))
    high = int(articles.get("high", 60000))
    disk = scope.get("estimated_disk", {})
    temp_low = int(disk.get("temp_scope_db_low", 2_684_354_560))
    temp_high = int(disk.get("temp_scope_db_high", 4_294_967_296))
    text_per_low = int(disk.get("text_db_per_article_low", 30000))
    text_per_high = int(disk.get("text_db_per_article_high", 55000))
    image_average = int(disk.get("image_bytes_average", 122880))
    image_bytes = max_images * image_average if images == "free" else 0
    text_low = low * text_per_low
    text_high = high * text_per_high
    peak = dump_bytes + temp_high + text_high + image_bytes
    installed = text_high + image_bytes
    free = shutil.disk_usage(".").free
    plan = {
        "generated_at": utc_now(),
        "approved": False,
        "scope_file": str(DEFAULT_SCOPE),
        "scope_version": scope.get("version"),
        "roots": scope["roots"],
        "max_depth": scope.get("max_depth"),
        "article_estimate_low": low,
        "article_estimate_high": high,
        "article_estimate_method": articles.get("method", ""),
        "dump_url": url,
        "dump_bytes": dump_bytes,
        "dump_last_modified": modified,
        "images": images,
        "max_images": max_images if images == "free" else 0,
        "temp_bytes_low": temp_low,
        "temp_bytes_high": temp_high,
        "text_bytes_low": text_low,
        "text_bytes_high": text_high,
        "image_bytes": image_bytes,
        "peak_disk_bytes": peak,
        "installed_bytes_after_cleanup": installed,
        "free_bytes_now": free,
        "fits_now": free > peak,
        "reference_counts": scope.get("reference_counts", []),
        "note": (
            "The exact article count is computed during pass 1, before article text is imported. "
            "The downloaded dump and temporary category database can be deleted after import."
        ),
    }
    Path(plan_path).parent.mkdir(parents=True, exist_ok=True)
    Path(plan_path).write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return plan


def print_plan(plan: dict[str, Any]) -> None:
    print("")
    print("OCTOBBS / IMPORT PLAN")
    print("=" * 72)
    print("Scope roots:")
    for root in plan["roots"]:
        print(f"  Category:{root}")
    print("")
    print(f"Article count: estimated {plan['article_estimate_low']:,}-{plan['article_estimate_high']:,}")
    print("  Exact count is printed after the dump scope pass (before article text is imported).")
    print(f"Download:      {human_bytes(plan['dump_bytes'])}  ({plan['dump_bytes']:,} bytes)")
    print(f"Temp scope DB: {human_bytes(plan['temp_bytes_low'])}-{human_bytes(plan['temp_bytes_high'])}")
    print(f"Text + FTS5:   {human_bytes(plan['text_bytes_low'])}-{human_bytes(plan['text_bytes_high'])}")
    if plan["images"] == "free":
        print(
            f"Images:        up to {plan['max_images']:,} free-licensed files, "
            f"about {human_bytes(plan['image_bytes'])}"
        )
    else:
        print("Images:        none")
    print(f"Peak disk:     about {human_bytes(plan['peak_disk_bytes'])}")
    print(f"After cleanup: about {human_bytes(plan['installed_bytes_after_cleanup'])}")
    print(f"Free disk now: {human_bytes(plan['free_bytes_now'])}")
    if not plan["fits_now"]:
        print("WARNING: the peak estimate does not fit on the current disk.")
    print("")
    print("No download has started. Review data/import-plan.json.")
    print("To approve and start: add --approve to the import command.")
    print("")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _page_from_element(element: ET.Element) -> dict[str, Any]:
    page: dict[str, Any] = {"ns": 0, "redirect": None, "text": "", "revision_id": None, "timestamp": None}
    for child in element:
        tag = _local(child.tag)
        if tag == "title":
            page["title"] = (child.text or "").strip()
        elif tag == "ns":
            try:
                page["ns"] = int(child.text or 0)
            except ValueError:
                page["ns"] = 0
        elif tag == "id" and page.get("id") is None:
            try:
                page["id"] = int(child.text or 0)
            except ValueError:
                page["id"] = 0
        elif tag == "redirect":
            page["redirect"] = child.attrib.get("title")
        elif tag == "revision":
            for revision_child in child:
                revision_tag = _local(revision_child.tag)
                if revision_tag == "id":
                    try:
                        page["revision_id"] = int(revision_child.text or 0)
                    except ValueError:
                        pass
                elif revision_tag == "timestamp":
                    page["timestamp"] = revision_child.text
                elif revision_tag == "text":
                    page["text"] = revision_child.text or ""
    return page


def iter_pages(path: str | Path) -> Iterator[dict[str, Any]]:
    path = Path(path)
    with path.open("rb") as check:
        magic = check.read(3)
    opener = bz2.open if magic == b"BZh" else open
    with opener(path, "rb") as handle:  # type: ignore[operator]
        context = ET.iterparse(handle, events=("end",))
        root = None
        seen = 0
        for _event, element in context:
            root = getattr(context, "root", root)
            if _local(element.tag) != "page":
                continue
            page = _page_from_element(element)
            element.clear()
            seen += 1
            if root is not None and seen % 2000 == 0:
                root.clear()
            yield page


def normalize_category(name: str) -> str:
    name = name.replace("_", " ").strip()
    return name[:1].upper() + name[1:] if name else name


def normalize_redirect_target(target: str) -> str:
    target = target.split("#", 1)[0].replace("_", " ").strip()
    return target[:1].upper() + target[1:] if target else target


def _scope_db(path: Path) -> sqlite3.Connection:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        PRAGMA journal_mode = OFF;
        PRAGMA synchronous = OFF;
        PRAGMA temp_store = MEMORY;
        CREATE TABLE pages (
          id INTEGER PRIMARY KEY,
          title TEXT NOT NULL,
          ns INTEGER NOT NULL,
          redirect TEXT
        );
        CREATE INDEX idx_pages_ns_title ON pages(ns, title COLLATE NOCASE);
        CREATE TABLE cats (
          page_id INTEGER NOT NULL,
          cat TEXT NOT NULL,
          PRIMARY KEY (page_id, cat)
        );
        CREATE INDEX idx_cats_cat ON cats(cat);
        """
    )
    return conn


def build_scope_graph(
    dump_path: str | Path, scope_db_path: Path
) -> dict[str, int]:
    print(f"Scope pass: reading {dump_path} ...")
    started = time.time()
    conn = _scope_db(scope_db_path)
    page_rows: list[tuple[int, str, int, str | None]] = []
    cat_rows: list[tuple[int, str]] = []
    pages_seen = 0
    stored = 0
    for page in iter_pages(dump_path):
        pages_seen += 1
        if page["ns"] not in (0, 14):
            continue
        title = page.get("title") or ""
        if not title:
            continue
        redirect = page.get("redirect")
        if redirect:
            redirect = normalize_redirect_target(redirect)
        page_id = int(page.get("id") or 0)
        if not page_id:
            continue
        page_rows.append((page_id, title, int(page["ns"]), redirect))
        if page["ns"] in (0, 14) and page.get("text"):
            for category in extract_categories(page["text"]):
                cat_rows.append((page_id, normalize_category(category)))
        stored += 1
        if len(page_rows) >= 5000:
            conn.executemany(
                "INSERT OR IGNORE INTO pages(id, title, ns, redirect) VALUES (?,?,?,?)",
                page_rows,
            )
            conn.executemany(
                "INSERT OR IGNORE INTO cats(page_id, cat) VALUES (?,?)", cat_rows
            )
            conn.commit()
            page_rows.clear()
            cat_rows.clear()
        if pages_seen % 250000 == 0:
            elapsed = time.time() - started
            print(
                f"  {pages_seen:,} pages scanned / {stored:,} stored / "
                f"{elapsed/60:.1f} min",
                flush=True,
            )
    if page_rows:
        conn.executemany(
            "INSERT OR IGNORE INTO pages(id, title, ns, redirect) VALUES (?,?,?,?)",
            page_rows,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO cats(page_id, cat) VALUES (?,?)", cat_rows
        )
        conn.commit()
    conn.execute("ANALYZE")
    conn.close()
    elapsed = time.time() - started
    counts = {
        "pages_scanned": pages_seen,
        "pages_stored": stored,
        "scope_pass_seconds": int(elapsed),
        "scope_db_bytes": scope_db_path.stat().st_size if scope_db_path.exists() else 0,
    }
    print(
        f"  scope graph ready: {stored:,} pages in {elapsed/60:.1f} min, "
        f"{human_bytes(counts['scope_db_bytes'])}"
    )
    return counts


def traverse_scope(
    scope: dict[str, Any], scope_db_path: Path
) -> tuple[set[int], dict[int, str], dict[str, Any]]:
    print("Scope pass: traversing categories ...")
    started = time.time()
    conn = sqlite3.connect(str(scope_db_path))
    conn.row_factory = sqlite3.Row
    category_excludes = [re.compile(p, re.I) for p in scope["exclude_category_patterns"]]
    title_excludes = [re.compile(p, re.I) for p in scope["exclude_title_patterns"]]
    max_depth = int(scope.get("max_depth", 12))
    max_articles = int(scope.get("max_articles", 150000))

    roots: list[tuple[str, int]] = []
    missing: list[str] = []
    for root in scope["roots"]:
        name = normalize_category(root)
        row = conn.execute(
            "SELECT id FROM pages WHERE ns = 14 AND title = ? COLLATE NOCASE",
            ("Category:" + name,),
        ).fetchone()
        if row:
            roots.append((name, 0))
        else:
            missing.append(name)

    queue: list[tuple[str, int]] = list(roots)
    seen: set[str] = set()
    selected: set[int] = set()
    titles: dict[int, str] = {}
    excluded_categories = 0
    excluded_titles = 0
    categories_visited = 0
    members_seen = 0

    while queue:
        category, depth = queue.pop()
        key = category.casefold()
        if key in seen:
            continue
        seen.add(key)
        categories_visited += 1
        rows = conn.execute(
            """SELECT p.id, p.title, p.ns, p.redirect
               FROM cats c JOIN pages p ON p.id = c.page_id
               WHERE c.cat = ?""",
            (category,),
        ).fetchall()
        for row in rows:
            members_seen += 1
            if row["ns"] == 14:
                child = row["title"][9:] if row["title"].lower().startswith("category:") else row["title"]
                child = normalize_category(child)
                if any(pattern.search(child) for pattern in category_excludes):
                    excluded_categories += 1
                    continue
                if depth < max_depth:
                    queue.append((child, depth + 1))
                continue
            if row["ns"] != 0 or row["redirect"]:
                continue
            title = row["title"]
            if any(pattern.search(title) for pattern in title_excludes):
                excluded_titles += 1
                continue
            selected.add(int(row["id"]))
            titles[int(row["id"])] = title
            if len(selected) > max_articles:
                raise RuntimeError(
                    f"Scope selected more than {max_articles:,} articles. "
                    "Tighten scope.json before importing."
                )
        if categories_visited % 2000 == 0:
            print(
                f"  {categories_visited:,} categories / {len(selected):,} articles / "
                f"{len(queue):,} queued",
                flush=True,
            )
    conn.close()
    report = {
        "generated_at": utc_now(),
        "roots": scope["roots"],
        "roots_missing": missing,
        "categories_visited": categories_visited,
        "categories_excluded": excluded_categories,
        "articles_selected": len(selected),
        "title_exclusions": excluded_titles,
        "category_members_seen": members_seen,
        "max_depth": max_depth,
        "traversal_seconds": int(time.time() - started),
    }
    print(
        f"  exact scope: {len(selected):,} articles in {categories_visited:,} categories "
        f"({excluded_categories:,} excluded categories, {excluded_titles:,} excluded titles)"
    )
    if missing:
        print(f"  roots not found: {', '.join(missing)}")
    return selected, titles, report


def is_disambiguation(text: str, markers: list[str]) -> bool:
    lowered = text[:4000].lower()
    return any(marker.lower() in lowered for marker in markers)


def import_articles(
    dump_path: str | Path,
    selected: set[int],
    titles: dict[int, str],
    db_path: Path,
    media_dir: Path,
    scope: dict[str, Any],
    images: str,
    max_images: int,
) -> tuple[Builder, dict[str, Any]]:
    print("Article pass: streaming the dump again ...")
    started = time.time()
    selected_keys = {normalize_title(title) for title in titles.values()}
    builder = Builder(db_path)
    pages_seen = 0
    parsed = 0
    redirects = 0
    skipped_disambiguation = 0
    markers = scope.get("disambiguation_markers", [])
    for page in iter_pages(dump_path):
        pages_seen += 1
        if page["ns"] != 0:
            continue
        title = page.get("title") or ""
        if page.get("redirect"):
            target = normalize_redirect_target(page["redirect"])
            if normalize_title(target) in selected_keys:
                builder.add_redirect(title, target)
                redirects += 1
            continue
        page_id = int(page.get("id") or 0)
        if page_id not in selected:
            continue
        text = page.get("text") or ""
        if not text:
            continue
        if is_disambiguation(text, markers):
            skipped_disambiguation += 1
            continue
        article = parse_article(text, title)
        if article["redirect"]:
            builder.add_redirect(title, article["redirect"])
            continue
        classified = classify(
            title,
            article["categories"],
            article["taxobox"],
            article["plain"][:900],
        )
        source_url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(
            title.replace(" ", "_"), safe=""
        )
        builder.add_article(
            {
                "pageid": page_id,
                "title": title,
                "scientific_name": article["scientific_name"],
                "summary": article["summary"],
                "body": article["body"],
                "plain": article["plain"],
                "group": classified["group"],
                "groups": classified["groups"],
                "habitat": classified["habitat"],
                "status": article["status"],
                "source_url": source_url,
                "revision_id": page.get("revision_id"),
                "revision_timestamp": page.get("timestamp"),
                "license": WIKIPEDIA_LICENSE,
                "links": article["links"],
            }
        )
        parsed += 1
        if parsed % 2000 == 0:
            print(
                f"  {parsed:,} articles parsed / {pages_seen:,} pages read / "
                f"{(time.time()-started)/60:.1f} min",
                flush=True,
            )
    print(
        f"  article pass done: {parsed:,} articles, {redirects:,} redirects, "
        f"{skipped_disambiguation:,} disambiguation pages skipped"
    )
    stats = {
        "pages_scanned": pages_seen,
        "articles_parsed": parsed,
        "redirects": redirects,
        "disambiguation_skipped": skipped_disambiguation,
        "article_pass_seconds": int(time.time() - started),
    }
    if images == "free":
        attach_images(builder, media_dir, max_images)
    return builder, stats


def attach_images(builder: Builder, media_dir: Path, max_images: int) -> None:
    print(f"Image pass: looking for up to {max_images:,} free-licensed lead images ...")
    builder.flush()
    rows = list(
        builder.conn.execute(
            "SELECT id, title FROM articles WHERE image_id IS NULL ORDER BY id"
        )
    )
    cache: dict[str, dict[str, Any] | None] = {}
    added = 0
    for start in range(0, len(rows), 50):
        batch = rows[start : start + 50]
        titles = [row["title"] for row in batch]
        try:
            data = api_get(
                {
                    "action": "query",
                    "prop": "pageimages",
                    "piprop": "name",
                    "pilicense": "free",
                    "titles": "|".join(titles),
                }
            )
        except RuntimeError as error:
            print(f"  image lookup stopped: {error}")
            break
        file_for: dict[str, str] = {}
        for page in data.get("query", {}).get("pages", []):
            name = (page.get("pageimage") or "").replace("_", " ")
            if name:
                file_for[page.get("title", "")] = name
        files = sorted(set(file_for.values()))
        if files:
            try:
                metadata = fetch_image_info(files)
            except RuntimeError as error:
                print(f"  image metadata stopped: {error}")
                break
            for title, file_name in file_for.items():
                if added >= max_images:
                    break
                if file_name in cache:
                    image = cache[file_name]
                else:
                    meta = metadata.get(file_name)
                    image = save_image(meta, media_dir, f"{title} image") if meta else None
                    cache[file_name] = image
                    if image:
                        builder.add_image(image)
                if not image:
                    continue
                article_id = builder.titles.get(normalize_title(title))
                if article_id:
                    builder.set_image(article_id, image["id"])
                    added += 1
            builder.conn.commit()
        if added and added % 250 < 50:
            print(f"  {added:,} images stored", flush=True)
        time.sleep(0.25)
    print(f"  image pass done: {added:,} credited images")


def download_dump(url: str, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    existing = partial.stat().st_size if partial.exists() else 0
    headers = {"User-Agent": UA}
    if existing:
        headers["Range"] = f"bytes={existing}-"
        print(f"Resuming download at {human_bytes(existing)} ...")
    request = urllib.request.Request(url, headers=headers)
    print(f"Downloading {url}")
    with urllib.request.urlopen(request, timeout=120) as response:
        if existing and response.status != 206:
            print("Server does not support resume; restarting from zero.")
            existing = 0
            partial.unlink(missing_ok=True)
        total = int(response.headers.get("Content-Length") or 0)
        if existing and response.status == 206:
            content_range = response.headers.get("Content-Range", "")
            match = re.search(r"/(\d+)$", content_range)
            if match:
                total = int(match.group(1))
        else:
            total = total or int(response.headers.get("Content-Length") or 0)
        mode = "ab" if existing else "wb"
        downloaded = existing
        with partial.open(mode) as handle:
            last_report = 0.0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                downloaded += len(chunk)
                now = time.time()
                if now - last_report > 2:
                    percent = (downloaded / total * 100) if total else 0
                    print(
                        f"  {human_bytes(downloaded)}"
                        + (f" / {human_bytes(total)} ({percent:.1f}%)" if total else ""),
                        flush=True,
                    )
                    last_report = now
    if total and partial.stat().st_size != total:
        raise RuntimeError(
            f"Download incomplete: {partial.stat().st_size:,} of {total:,} bytes. "
            "Run the import again to resume."
        )
    partial.replace(target)
    print(f"Download complete: {target} ({human_bytes(target.stat().st_size)})")
    return target


def run_import(
    scope_path: str | Path = DEFAULT_SCOPE,
    dump_path: str | Path | None = None,
    db_path: str | Path = DEFAULT_DB,
    media_dir: str | Path = DEFAULT_MEDIA,
    work_db_path: str | Path = DEFAULT_WORK_DB,
    plan_path: str | Path = DEFAULT_PLAN,
    scope_report_path: str | Path = DEFAULT_SCOPE_REPORT,
    images: str = "free",
    max_images: int = 20000,
    approve: bool = False,
    keep_work_db: bool = False,
) -> int:
    scope = load_scope(scope_path)
    plan = scope_plan(scope, images, max_images, plan_path)
    print_plan(plan)
    if not approve:
        return 2

    dump = Path(dump_path) if dump_path else DEFAULT_DUMP
    if not dump.exists():
        print("--approve received. Starting the approved download.")
        download_dump(scope["dump"]["url"], dump)
    else:
        print(f"Using local dump: {dump}")

    work_db = Path(work_db_path)
    graph_counts = build_scope_graph(dump, work_db)
    selected, titles, report = traverse_scope(scope, work_db)
    report.update(graph_counts)
    report["dump_url"] = scope["dump"]["url"]
    report["dump_bytes"] = dump.stat().st_size
    Path(scope_report_path).parent.mkdir(parents=True, exist_ok=True)
    Path(scope_report_path).write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Scope report: {scope_report_path}")
    if not selected:
        print("No articles were selected. Check scope.json and the roots.")
        return 1

    builder, stats = import_articles(
        dump,
        selected,
        titles,
        Path(db_path),
        Path(media_dir),
        scope,
        images,
        max_images,
    )
    final = builder.finalize(
        {
            "edition": "full",
            "edition_label": "LOCAL FULL EDITION",
            "edition_note": "Built from the English Wikipedia pages-articles dump.",
            "source": "English Wikipedia (pages-articles dump)",
            "source_url": "https://en.wikipedia.org/",
            "dump_url": scope["dump"]["url"],
            "dump_bytes": str(dump.stat().st_size),
            "dump_last_modified": plan.get("dump_last_modified") or "",
            "scope": str(scope_path),
            "scope_version": str(scope.get("version")),
            "scope_report": str(scope_report_path),
            "license": WIKIPEDIA_LICENSE,
            "license_url": WIKIPEDIA_LICENSE_URL,
            "images_requested": images,
        }
    )
    report.update(stats)
    report["builder"] = final
    report["db_bytes"] = Path(db_path).stat().st_size
    Path(scope_report_path).write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print("")
    print("IMPORT COMPLETE")
    print(f"  database: {db_path} ({human_bytes(Path(db_path).stat().st_size)})")
    print(f"  articles: {final['articles']:,}")
    print(f"  redirects: {final['redirects']:,}")
    print(f"  images: {final['images']:,}")
    print(f"  cross-links resolved: {final['links_resolved']:,} of {final['links']:,}")
    print(f"  scope report: {scope_report_path}")
    if not keep_work_db and work_db.exists():
        work_db.unlink()
        print(f"  removed temporary scope database: {work_db}")
    print("")
    print("Launch: python3 octobbs.py serve --open")
    return 0
