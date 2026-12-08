"""Import-time Wikimedia helpers.

Only this module talks to the network.  The served app never imports it, so
reading and search continue to work with networking disabled.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API = "https://en.wikipedia.org/w/api.php"
UA = "octoBBS/1.0 (local offline encyclopaedia; one-time import; no telemetry)"
MAX_IMAGE_BYTES = 3 * 1024 * 1024
ALLOWED_LICENSE_RE = re.compile(
    r"^(cc0|cc[ -]by(-sa)?( \d(\.\d)?)?|public domain|pd(-|$))", re.I
)
REJECT_LICENSE_RE = re.compile(r"(-nc\b|-nd\b|non[- ]?free|fair ?use)", re.I)


def api_get(params: dict[str, Any], retries: int = 3) -> dict[str, Any]:
    query = {"format": "json", "formatversion": "2", **params}
    url = API + "?" + urllib.parse.urlencode(query)
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            last_error = error
            if attempt + 1 < retries:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Wikimedia API request failed: {last_error}")


def clean_html_text(value: str | None) -> str:
    if not value:
        return ""
    value = re.sub(r"<[^>]{1,500}>", " ", value)
    value = html.unescape(value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def clean_credit(value: str) -> str:
    """Keep the author name; the file page is stored separately as the source."""
    value = re.sub(r"\[\d+\]", " ", value)
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"\s*/\s*/\s*", " / ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip(" /;,.")


def licence_record(extmetadata: dict[str, Any]) -> dict[str, str] | None:
    """Return credit/licence fields only when both are complete and reusable."""

    def field(name: str) -> str:
        entry = extmetadata.get(name) or {}
        return clean_html_text(str(entry.get("value", "")))

    short = field("LicenseShortName") or field("UsageTerms")
    licence_url = field("LicenseUrl")
    artist = field("Artist") or field("Attribution")
    credit = field("Credit")
    if not short or not artist:
        return None
    if REJECT_LICENSE_RE.search(short) or not ALLOWED_LICENSE_RE.match(short):
        return None
    if not licence_url:
        lowered = short.lower()
        if "cc0" in lowered:
            licence_url = "https://creativecommons.org/publicdomain/zero/1.0/"
        elif "public domain" in lowered or lowered.startswith("pd"):
            licence_url = "https://creativecommons.org/publicdomain/mark/1.0/"
        else:
            return None
    if not licence_url.startswith("https://"):
        licence_url = licence_url.replace("http://", "https://", 1)
    if not licence_url.startswith("https://"):
        return None
    attribution = clean_credit(artist)
    if not attribution:
        attribution = clean_credit(credit)
    if not attribution:
        return None
    return {
        "license": short,
        "license_url": licence_url,
        "credit": attribution,
    }


def fetch_image_info(file_names: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch Commons/enwiki metadata for File: titles, without downloading."""
    out: dict[str, dict[str, Any]] = {}
    unique = []
    for name in file_names:
        name = name.strip()
        if name and name not in unique:
            unique.append(name)
    for start in range(0, len(unique), 20):
        batch = unique[start : start + 20]
        data = api_get(
            {
                "action": "query",
                "prop": "imageinfo",
                "iiprop": "url|size|extmetadata",
                "iiurlwidth": "640",
                "titles": "|".join("File:" + name for name in batch),
            }
        )
        for page in data.get("query", {}).get("pages", []):
            title = page.get("title", "")
            if not title.lower().startswith("file:"):
                continue
            name = title[5:].replace("_", " ")
            infos = page.get("imageinfo") or []
            if not infos:
                continue
            info = infos[0]
            extmetadata = info.get("extmetadata") or {}
            licence = licence_record(extmetadata)
            if not licence:
                continue
            description_url = info.get("descriptionurl") or ""
            if not description_url.startswith("https://"):
                description_url = (
                    "https://commons.wikimedia.org/wiki/"
                    + urllib.parse.quote(title.replace(" ", "_"), safe="")
                )
            out[name] = {
                "thumburl": info.get("thumburl") or "",
                "url": info.get("url") or "",
                "source_url": description_url,
                "width": info.get("thumbwidth") or info.get("width"),
                "height": info.get("thumbheight") or info.get("height"),
                **licence,
            }
        time.sleep(0.35)
    return out


def _image_type(data: bytes) -> tuple[str, str] | None:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return ".gif", "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    return None


def save_image(
    meta: dict[str, Any], media_dir: str | Path, alt: str
) -> dict[str, Any] | None:
    """Download one already-licensed image and return a local image record."""
    url = meta.get("thumburl") or meta.get("url") or ""
    if not url.startswith("https://"):
        return None
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read(MAX_IMAGE_BYTES + 1)
    except (urllib.error.URLError, TimeoutError):
        return None
    if len(data) > MAX_IMAGE_BYTES:
        return None
    kind = _image_type(data)
    if not kind:
        return None
    extension, mime = kind
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    filename = digest + extension
    directory = Path(media_dir)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / filename
    if not target.exists():
        target.write_bytes(data)
    return {
        "id": digest,
        "filename": filename,
        "mime": mime,
        "credit": meta["credit"],
        "license": meta["license"],
        "license_url": meta["license_url"],
        "source_url": meta["source_url"],
        "alt": alt,
        "width": meta.get("width"),
        "height": meta.get("height"),
    }
