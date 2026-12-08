#!/usr/bin/env python3
"""Build the octoBBS desktop bundles: a macOS .app and a portable Linux folder.

Both bundles carry their own copy of the code, the web assets and one database,
so they run with nothing but Python 3 (with SQLite FTS5) on the machine.

    python3 tools/package.py --db data/octobbs.db
    python3 tools/package.py --db data/sample.db --smoke --out dist-smoke

The database's edition label is checked first: a SAMPLE database is refused
unless --smoke is given, so a release can never ship the sample by accident.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from octobbs import __version__ as CODE_VERSION  # noqa: E402

APP_NAME = "octoBBS"

APP_FILES = ("octobbs.py", "README.md", "SCOPE.md", "CONSTRAINTS.md", "LICENSE", "scope.json")
APP_DIRS = ("octobbs", "web")

LAUNCHER = """#!/bin/bash
# octoBBS launcher: serves the bundled edition on loopback and opens a browser.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="$HERE/Resources/app"
LOG="${HOME}/Library/Logs/octoBBS.log"
mkdir -p "$(dirname "$LOG")"
args=(serve --open)
if [ -n "${OCTOBBS_NO_BROWSER:-}" ]; then
  args=(serve)
fi
exec /usr/bin/env python3 "$APP/octobbs.py" "${args[@]}" "$@" >>"$LOG" 2>&1
"""

LINUX_LAUNCHER = """#!/usr/bin/env bash
# octoBBS launcher: serves the bundled edition on loopback and opens a browser.
# Prints what is missing instead of failing with no message.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

give_up() {
  printf '%s\n' "$@"
  exit 1
}

if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  give_up \
    "octoBBS needs Python 3, and this computer has no python3 command." \
    "Install it once, then run this script again:" \
    "    sudo apt install python3"
fi

if ! "$PY" -c 'import sqlite3; sqlite3.connect(":memory:").execute("create virtual table t using fts5(x)")' >/dev/null 2>&1; then
  give_up \
    "octoBBS could not use the SQLite full-text search in $PY" \
    "($(command -v "$PY"))." \
    "On Debian or Q4OS try:  sudo apt install python3 libsqlite3-0"
fi

args=(serve)
if [ -z "${OCTOBBS_NO_BROWSER:-}" ]; then
  args=(serve --open)
fi
printf 'octoBBS: http://127.0.0.1:8723/   (Ctrl+C stops it)\n'
exec "$PY" "$HERE/octobbs.py" "${args[@]}" "$@"
"""

DESKTOP_ENTRY = """[Desktop Entry]
Type=Application
Name=octoBBS
GenericName=Marine Life Encyclopedia
Comment=Local-only, offline encyclopedia of fish and marine life
Exec=octobbs.sh
Icon=octobbs
Terminal=false
Categories=Education;Science;Viewer;
Keywords=fish;marine;encyclopedia;offline;
"""

ICON_SIZES = (16, 32, 64, 128, 256, 512)

# Built from web/mascot.png with sips and iconutil. Used as-is when the macOS
# icon tools are absent, so the bundle can also be built on Linux.
PRESET_ICNS = ROOT / "web" / "octobbs.icns"


def human(value: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GiB"


def tree_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def read_edition(db: Path) -> dict[str, str]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        meta = {row[0]: row[1] for row in conn.execute("SELECT key, value FROM meta")}
        meta["_articles"] = str(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0])
        return meta
    finally:
        conn.close()


def copy_app(stage: Path) -> None:
    for name in APP_FILES:
        source = ROOT / name
        if source.exists():
            shutil.copy2(source, stage / name)
    for name in APP_DIRS:
        shutil.copytree(
            ROOT / name,
            stage / name,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
        )
    (stage / "data").mkdir(parents=True, exist_ok=True)


def make_icns(png: Path, destination: Path) -> bool:
    """Build icon.icns with the macOS tools, if they are present."""
    sips = shutil.which("sips")
    iconutil = shutil.which("iconutil")
    if not (sips and iconutil):
        if not PRESET_ICNS.exists():
            return False
        shutil.copy2(PRESET_ICNS, destination)
        return True
    iconset = destination.parent / "octobbs.iconset"
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir()
    for size in ICON_SIZES:
        for scale in (1, 2):
            pixels = size * scale
            suffix = "" if scale == 1 else "@2x"
            target = iconset / f"icon_{size}x{size}{suffix}.png"
            subprocess.run(
                [sips, "-z", str(pixels), str(pixels), str(png), "--out", str(target)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    subprocess.run(
        [iconutil, "-c", "icns", str(iconset), "-o", str(destination)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    shutil.rmtree(iconset)
    return True


def build_mac(stage: Path, out: Path, edition: dict[str, str], png: Path) -> Path:
    bundle = out / f"{APP_NAME}.app"
    if bundle.exists():
        shutil.rmtree(bundle)
    contents = bundle / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    resources = contents / "Resources"
    resources.mkdir()

    shutil.copytree(stage, resources / "app")
    launcher = contents / "MacOS" / APP_NAME
    launcher.write_text(LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)

    has_icon = make_icns(png, resources / "octobbs.icns")
    plist = {
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleIdentifier": "org.octobbs.desktop",
        "CFBundleExecutable": APP_NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": CODE_VERSION,
        "CFBundleVersion": CODE_VERSION,
        "CFBundleIconFile": "octobbs" if has_icon else "",
        "LSMinimumSystemVersion": "10.13",
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "Article text: English Wikipedia, CC BY-SA 4.0.",
    }
    (contents / "Info.plist").write_bytes(plistlib.dumps(plist))
    return bundle


def build_linux(stage: Path, out: Path, edition: dict[str, str], png: Path) -> Path:
    folder = out / "octoBBS-linux"
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(stage, folder)
    launcher = folder / "octobbs.sh"
    launcher.write_text(LINUX_LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)
    (folder / "octobbs.desktop").write_text(DESKTOP_ENTRY, encoding="utf-8")
    icon = folder / "octobbs.png"
    sips = shutil.which("sips")
    if sips:
        subprocess.run(
            [sips, "-z", "256", "256", str(png), "--out", str(icon)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        shutil.copy2(png, icon)
    (folder / "INSTALL.txt").write_text(
        "octoBBS (Linux)\n"
        "================\n\n"
        "Requirements: Python 3.9+ built with SQLite FTS5. No other dependencies,\n"
        "no network. If python3 is missing, install it once:\n"
        "    sudo apt install python3 libsqlite3-0\n\n"
        "Run:      ./octobbs.sh\n"
        "          (if the file manager will not start it, run it in a terminal:\n"
        "           chmod +x octobbs.sh; ./octobbs.sh)\n"
        "Install:  copy this folder anywhere, then\n"
        "          cp octobbs.desktop ~/.local/share/applications/\n"
        "          cp octobbs.png ~/.local/share/icons/\n"
        "          (edit Exec=/path/to/octobbs.sh if the folder moved)\n\n"
        "The server listens on 127.0.0.1:8723 only. Add --port 8800 to move it.\n",
        encoding="utf-8",
    )
    archive = out / f"octoBBS-linux-{CODE_VERSION}.tar.gz"
    if archive.exists():
        archive.unlink()
    with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
        tar.add(folder, arcname=folder.name)
    return archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the octoBBS desktop bundles.")
    parser.add_argument("--db", type=Path, default=ROOT / "data/octobbs.db")
    parser.add_argument("--media-dir", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--only", choices=["mac", "linux"], default=None)
    parser.add_argument(
        "--smoke", action="store_true", help="allow a SAMPLE database (layout test only)"
    )
    args = parser.parse_args(argv)

    db = args.db if args.db.is_absolute() else ROOT / args.db
    if not db.exists():
        print(f"octoBBS: no database at {db}", file=sys.stderr)
        print("Run the full import first: python3 octobbs.py import --approve", file=sys.stderr)
        return 1

    edition = read_edition(db)
    if edition.get("edition") == "sample" and not args.smoke:
        print(
            f"octoBBS: {db} is the SAMPLE edition; refusing to package it.\n"
            "Import the full dump first, or pass --smoke for a layout test.",
            file=sys.stderr,
        )
        return 2

    media = args.media_dir or db.parent / "media"
    out = args.out if args.out.is_absolute() else ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)

    with __import__("tempfile").TemporaryDirectory() as tmp:
        stage = Path(tmp) / "app"
        stage.mkdir()
        copy_app(stage)
        shutil.copy2(db, stage / "data" / "octobbs.db")
        if media.exists():
            shutil.copytree(media, stage / "data" / "media")
        for extra in ("catalog.txt", "scope-report.json", "import-plan.json"):
            source = ROOT / "data" / extra
            if source.exists():
                shutil.copy2(source, stage / "data" / extra)
        (stage / "data" / "EDITION.txt").write_text(
            f"{edition.get('edition_label', 'UNKNOWN')}\n"
            f"edition: {edition.get('edition', 'unknown')}\n"
            f"articles: {edition.get('_articles', '0')}\n"
            f"built: {edition.get('built_at', 'unknown')}\n"
            f"images: {edition.get('image_count', '0')}\n",
            encoding="utf-8",
        )

        payload = tree_size(stage)
        png = ROOT / "web" / "mascot.png"
        results: list[tuple[str, Path, int]] = []
        if args.only in (None, "mac"):
            bundle = build_mac(stage, out, edition, png)
            results.append(("macOS .app", bundle, tree_size(bundle)))
        if args.only in (None, "linux"):
            archive = build_linux(stage, out, edition, png)
            results.append(("Linux tarball", archive, archive.stat().st_size))

    print(f"database: {db} ({human(db.stat().st_size)}, edition {edition.get('edition')})")
    print(f"articles: {edition.get('_articles')}")
    print(f"payload:  {human(payload)}")
    for label, path, size in results:
        print(f"{label:<16} {path}  {human(size)}")
    summary = {
        "edition": edition.get("edition"),
        "articles": int(edition.get("_articles", 0)),
        "built": edition.get("built_at"),
        "payload_bytes": payload,
        "outputs": [{"label": label, "path": str(path), "bytes": size} for label, path, size in results],
    }
    (out / "build.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
