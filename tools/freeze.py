#!/usr/bin/env python3
"""Build a self-contained desktop folder with PyInstaller.

The folder carries its own Python interpreter, the code, the web assets and one
database, so the target machine needs no Python and no packages:

    python3 tools/freeze.py --target linux   --db data/sample.db --out dist
    python3 tools/freeze.py --target windows --db data/sample.db --out dist

The result is `dist/octoBBS-<target>/` plus a `.tar.gz` (Linux) or `.zip`
(Windows) of the same folder. PyInstaller does not cross-compile: run this on
the system you build for.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from octobbs import __version__ as CODE_VERSION  # noqa: E402

LINUX_LAUNCHER = """#!/usr/bin/env bash
# octoBBS launcher: serves the bundled edition on loopback and opens a browser.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
args=(serve)
if [ -z "${OCTOBBS_NO_BROWSER:-}" ]; then
  args=(serve --open)
fi
printf 'octoBBS: http://127.0.0.1:8723/   (Ctrl+C stops it)\\n'
exec "$HERE/octoBBS" "${args[@]}" "$@"
"""

WINDOWS_LAUNCHER = """@echo off
rem octoBBS launcher: serves the bundled edition on loopback and opens a browser.
cd /d "%~dp0"
set OPEN=--open
if defined OCTOBBS_NO_BROWSER set OPEN=
echo octoBBS: http://127.0.0.1:8723/   (close this window to stop)
"%~dp0octoBBS.exe" serve %OPEN% %*
"""

INSTALL = {
    "linux": """octoBBS (Linux)
================

This folder carries its own Python, the code, the web pages and the sample
database. No packages are needed and nothing is installed into the system.

Run:      ./octobbs.sh
          (or ./octoBBS in a terminal)

The server listens on 127.0.0.1:8723 only. Add --port 8800 to move it.
If no browser opens, open http://127.0.0.1:8723/ yourself.

One title at a time, on request (the only command that uses the network):

          ./octoBBS fetch --next
""",
    "windows": """octoBBS (Windows)
=================

This folder carries its own Python, the code, the web pages and the sample
database. No packages are needed and nothing is installed into the system.

Run:      double-click octobbs.bat
          (or run octoBBS.exe in a terminal)

The server listens on 127.0.0.1:8723 only. Add --port 8800 to move it.
If no browser opens, open http://127.0.0.1:8723/ yourself.

Windows may warn that the program is from an unknown publisher, because the
executable is not signed. Choose "More info", then "Run anyway".

One title at a time, on request (the only command that uses the network):

          octoBBS.exe fetch --next
""",
}


def human(value: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GiB"


def tree_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def build(target: str, db: Path, media: Path, out: Path) -> tuple[Path, Path]:
    if subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--version"], capture_output=True
    ).returncode != 0:
        raise SystemExit(
            "octoBBS: PyInstaller is not installed.\n"
            "Install it with: python3 -m pip install pyinstaller"
        )

    name = f"octoBBS-{target}"
    folder = out / name
    if folder.exists():
        shutil.rmtree(folder)
    suffix = ".zip" if target == "windows" else ".tar.gz"
    archive = out / f"{name}-{CODE_VERSION}{suffix}"
    if archive.exists():
        archive.unlink()

    separator = ";" if os.name == "nt" else ":"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        add_data = [(ROOT / "web", "web"), (db, f"data/{db.name}")]
        if media.exists():
            add_data.append((media, "data/media"))
        catalog_file = ROOT / "data" / "catalog.txt"
        if catalog_file.exists():
            add_data.append((catalog_file, "data"))

        command = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onedir",
            "--name",
            "octoBBS",
            "--contents-directory",
            ".",
            "--distpath",
            str(out),
            "--workpath",
            str(work / "build"),
            "--specpath",
            str(work),
        ]
        icon = ROOT / "web" / "octobbs.ico"
        if target == "windows" and icon.exists():
            command += ["--icon", str(icon)]
        for source, destination in add_data:
            command += ["--add-data", f"{source}{separator}{destination}"]
        command.append(str(ROOT / "octobbs.py"))
        subprocess.run(command, check=True)

        built = out / "octoBBS"
        if built.exists():
            if folder.exists():
                shutil.rmtree(folder)
            built.rename(folder)

    if target == "linux":
        launcher = folder / "octobbs.sh"
        launcher.write_text(LINUX_LAUNCHER, encoding="utf-8")
        launcher.chmod(0o755)
    else:
        (folder / "octobbs.bat").write_text(WINDOWS_LAUNCHER, encoding="utf-8")
    (folder / "INSTALL.txt").write_text(INSTALL[target], encoding="utf-8")
    icon_png = folder / "octobbs.png"
    shutil.copy2(ROOT / "web" / "mascot.png", icon_png)
    (folder / "data" / "EDITION.txt").write_text(
        f"octoBBS {CODE_VERSION}\nbuilt from: {db.name}\n", encoding="utf-8"
    )

    if target == "windows":
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for item in sorted(folder.rglob("*")):
                zf.write(item, item.relative_to(out))
    else:
        with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
            tar.add(folder, arcname=folder.name)
    return folder, archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a self-contained desktop folder with PyInstaller."
    )
    parser.add_argument("--target", choices=["linux", "windows"], default="linux")
    parser.add_argument("--db", type=Path, default=ROOT / "data/octobbs.db")
    parser.add_argument("--media-dir", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args(argv)

    db = args.db if args.db.is_absolute() else ROOT / args.db
    if not db.exists():
        print(f"octoBBS: no database at {db}", file=sys.stderr)
        return 1
    media = args.media_dir or db.parent / "media"
    out = args.out if args.out.is_absolute() else ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)

    folder, archive = build(args.target, db, media, out)
    print(f"database: {db} ({human(db.stat().st_size)})")
    print(f"folder:   {folder}  {human(tree_size(folder))}")
    print(f"archive:  {archive}  {human(archive.stat().st_size)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
