"""Build the labelled sample collection.

The sample is real Wikipedia revision text, fetched through the API, parsed by
the same code the dump importer uses, and stored in SQLite FTS5.  It exists so
the scope and the reading experience can be reviewed before a 26 GB download.
"""

from __future__ import annotations

import time
import urllib.parse
from pathlib import Path
from typing import Any

from . import WIKIPEDIA_LICENSE, WIKIPEDIA_LICENSE_URL
from .db import Builder, meta as read_meta, stats
from .importers import api_get, fetch_image_info, save_image
from .taxonomy import classify
from .wikitext import parse_article

SAMPLE_TITLES = [
    "Fish",
    "Shark",
    "Ocean sunfish",
    "Great white shark",
    "Clownfish",
    "Atlantic bluefin tuna",
    "Seahorse",
    "Coelacanth",
    "Manta ray",
    "Atlantic cod",
    "Oarfish",
    "Anglerfish",
    "Electric eel",
    "Arapaima",
    "Zebrafish",
    "Piranha",
    "Murray cod",
    "European perch",
    "Amazon river dolphin",
    "Giant Pacific octopus",
    "Blue whale",
    "Emperor penguin",
    "Sea otter",
    "Green sea turtle",
    "Moon jelly",
    "Giant clam",
    "Antarctic krill",
    "Starfish",
    "Sea anemone",
    "Giant tube worm",
    "Common bottlenose dolphin",
    "Hagfish",
    "Coral",
    "Kelp",
    "Sargassum",
    "Red algae",
    "Diatom",
    "Algae",
    "Seagrass",
    "Posidonia oceanica",
    "Zostera marina",
    "Halophila ovalis",
]


def _canonical_map(query: dict[str, Any]) -> dict[str, str]:
    normalized = {
        entry["from"]: entry["to"] for entry in query.get("normalized", [])
    }
    redirects = {entry["from"]: entry["to"] for entry in query.get("redirects", [])}

    def follow(title: str) -> str:
        title = normalized.get(title, title)
        seen: set[str] = set()
        while title in redirects and title not in seen:
            seen.add(title)
            title = redirects[title]
        return title

    return {title: follow(title) for title in SAMPLE_TITLES}


def fetch_sample_records() -> dict[str, dict[str, Any]]:
    pages: dict[str, dict[str, Any]] = {}
    canonical: dict[str, str] = {}
    for start in range(0, len(SAMPLE_TITLES), 20):
        batch = SAMPLE_TITLES[start : start + 20]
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
                "rdlimit": "500",
                "rdnamespace": "0",
                "titles": "|".join(batch),
            }
        )
        query = data.get("query", {})
        for requested, target in _canonical_map(query).items():
            if requested in batch:
                canonical[requested] = target
        for page in query.get("pages", []):
            if "missing" in page:
                continue
            pages[page["title"]] = page
        time.sleep(0.4)

    display_for: dict[str, str] = {}
    for requested in SAMPLE_TITLES:
        target = canonical.get(requested, requested)
        if target in pages and target not in display_for:
            display_for[target] = requested

    records: dict[str, dict[str, Any]] = {}
    for target, page in pages.items():
        revisions = page.get("revisions") or []
        if not revisions:
            continue
        revision = revisions[0]
        wikitext = (
            revision.get("slots", {}).get("main", {}).get("content")
            or revision.get("content")
            or ""
        )
        if not wikitext:
            continue
        display = display_for.get(target, target)
        aliases = {
            entry["title"]
            for entry in page.get("redirects", [])
            if entry.get("ns") == 0 and entry.get("title")
        }
        if display != target:
            aliases.add(target)
        source_url = (
            "https://en.wikipedia.org/wiki/"
            + urllib.parse.quote(target.replace(" ", "_"), safe="")
        )
        records[display] = {
            "requested": display,
            "canonical": target,
            "pageid": page["pageid"],
            "revision_id": revision.get("revid"),
            "revision_timestamp": revision.get("timestamp"),
            "wikitext": wikitext,
            "pageimage": (page.get("pageimage") or "").replace("_", " "),
            "aliases": sorted(aliases),
            "source_url": source_url,
        }
    return records


def build_sample(
    db_path: str | Path = "data/sample.db",
    media_dir: str | Path = "data/media",
) -> dict[str, Any]:
    print("Fetching sample revisions from the English Wikipedia API...")
    records = fetch_sample_records()
    if not records:
        raise RuntimeError("No sample articles were returned by the API.")

    print(f"Parsing {len(records)} articles...")
    parsed: dict[str, dict[str, Any]] = {}
    for display, raw in records.items():
        article = parse_article(raw["wikitext"], display)
        classified = classify(
            display,
            article["categories"],
            article["taxobox"],
            article["plain"][:900],
        )
        parsed[display] = {**article, **classified}

    file_names = sorted(
        {raw["pageimage"] for raw in records.values() if raw["pageimage"]}
    )
    print(f"Checking licences for {len(file_names)} lead images...")
    image_meta = fetch_image_info(file_names) if file_names else {}

    builder = Builder(db_path)
    images: dict[str, dict[str, Any]] = {}
    for display, raw in records.items():
        image_id = None
        name = raw["pageimage"]
        if name and name in image_meta:
            cached = images.get(name)
            if cached is None:
                cached = save_image(image_meta[name], media_dir, f"{display} image")
                if cached:
                    builder.add_image(cached)
                images[name] = cached or {}
            if cached:
                image_id = cached["id"]

        record = parsed[display]
        builder.add_article(
            {
                "pageid": raw["pageid"],
                "title": display,
                "scientific_name": record["scientific_name"],
                "summary": record["summary"],
                "body": record["body"],
                "plain": record["plain"],
                "group": record["group"],
                "groups": record["groups"],
                "habitat": record["habitat"],
                "status": record["status"],
                "source_url": raw["source_url"],
                "revision_id": raw["revision_id"],
                "revision_timestamp": raw["revision_timestamp"],
                "license": WIKIPEDIA_LICENSE,
                "image_id": image_id,
                "links": record["links"],
            }
        )
        for alias in raw["aliases"]:
            if alias and alias != display:
                builder.add_redirect(alias, display)

    summary = builder.finalize(
        {
            "edition": "sample",
            "edition_label": "SAMPLE COLLECTION",
            "edition_note": (
                "A curated sample of the scope, built from live English Wikipedia "
                "revisions. It is not the full import."
            ),
            "source": "English Wikipedia (revision text)",
            "source_url": "https://en.wikipedia.org/",
            "scope": "sample",
            "scope_version": "sample-1",
            "license": WIKIPEDIA_LICENSE,
            "license_url": WIKIPEDIA_LICENSE_URL,
            "canonical_count": str(len(records)),
        }
    )

    import sqlite3

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    db_stats = stats(conn)
    db_meta = read_meta(conn)
    conn.close()
    print(
        f"Sample database: {db_path}\n"
        f"  {db_stats['articles']} articles, {db_stats['images']} licensed images, "
        f"{db_stats['redirects']} redirect aliases, {summary['links']} cross-links"
    )
    print(f"  edition: {db_meta.get('edition_label')} / {db_path}")
    return {"path": str(db_path), **db_stats, **summary}
