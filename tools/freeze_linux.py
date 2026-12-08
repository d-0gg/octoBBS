#!/usr/bin/env python3
"""Build the self-contained Linux folder with PyInstaller.

The folder carries its own Python interpreter, the code, the web assets and one
database, so the target machine needs no Python and no packages:

    python3 tools/freeze_linux.py --db data/sample.db --out dist

The result is `dist/octoBBS-linux/` with `octobbs.sh` as the entry point, plus
`dist/octoBBS-linux-<version>.tar.gz`. PyInstaller does not cross-compile: run
this on Linux to get a Linux folder.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from octobbs import __version__ as CODE_VERSION  # noqa: E402

LAUNCHER = """#!/usr/bin/env bash
# octoBBS launcher: serves the bundled edition on loopback and opens a browser.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
args=(serve --open)
if [ -n "${OCTOBBS_NO_BROWSER:-}" ]; then
  args=(serve)
fi
echo "octoBBS: http://127.0.0.1:8723/  (press Ctrl+C to stop)"
exec "$HERE/octoBBS" "${args[@]}" "$@"
"""

DESKTOP_ENTRY = """[Desktop Entry]
Type=Application
Name=octoBBS
GenericName=Marine Life Encyclopedia
Comment=Local-only, offline encyclopedia of fish and marine life
Exec=octobbs.sh
TryExec=octobbs.sh
Icon=octobbs
Terminal=true
Categories=Education;Science;Viewer;
Keywords=fish;marine;encyclopedia;offline;
"""

INSTALL_TEXT = """octoBBS (Linux)
================

This folder is self-contained. It needs no Python, no packages and no
network. Nothing is installed into the system.

Run:      ./octobbs.sh
          (or double-click octobbs.sh in a file manager, or run ./octoBBS
          directly in a terminal)

Menu entry:
          cp octobbs.desktop ~/.local/share/applications/
          cp octobbs.png ~/.local/share/icons/
          then put the full path of octobbs.sh in the Exec= line, for example
          Exec=/home/you/octoBBS-linux/octobbs.sh

The server listens on 127.0.0.1:8723 only. Add --port 8800 to move it.
If no browser opens, open http://127.0.0.1:8723/ yourself.

The catalogue in data/catalog.txt lists every wanted title. One title at a
time, on request:

          ./octoBBS fetch --next

That is the only command that uses the network.
"""


def human(value: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GiB"


def tree_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def build(db: Path, media: Path, out: Path, name: str) -> tuple[Path, Path]:
    if subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--version"],
        capture_output=True,
    ).returncode != 0:
        raise SystemExit(
            "octoBBS: PyInstaller is not installed.\n"
            "Install it with: python3 -m pip install pyinstaller"
        )

    folder = out / name
    if folder.exists():
        shutil.rmtree(folder)
    archive = out / f"{name}-{CODE_VERSION}.tar.gz"
    if archive.exists():
        archive.unlink()

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        add_data = [
            (ROOT / "web", "web"),
            (ROOT / "scope.json", "."),
            (db, f"data/{db.name}"),
        ]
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
        for source, destination in add_data:
            command += ["--add-data", f"{source}:{destination}"]
        command.append(str(ROOT / "octobbs.py"))
        subprocess.run(command, check=True)

        built = out / "octoBBS"
        if built.exists():
            if folder.exists():
                shutil.rmtree(folder)
            built.rename(folder)

    launcher = folder / "octobbs.sh"
    launcher.write_text(LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)
    (folder / "octobbs.desktop").write_text(DESKTOP_ENTRY, encoding="utf-8")
    (folder / "INSTALL.txt").write_text(INSTALL_TEXT, encoding="utf-8")
    icon = folder / "octobbs.png"
    shutil.copy2(ROOT / "web" / "mascot.png", icon)
    (folder / "data" / "EDITION.txt").write_text(
        f"octoBBS {CODE_VERSION}\nbuilt: {json.dumps(str(db.name))}\n", encoding="utf-8"
    )

    with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
        tar.add(folder, arcname=folder.name)
    return folder, archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the self-contained Linux folder.")
    parser.add_argument("--db", type=Path, default=ROOT / "data/octobbs.db")
    parser.add_argument("--media-dir", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--name", default="octoBBS-linux")
    args = parser.parse_args(argv)

    db = args.db if args.db.is_absolute() else ROOT / args.db
    if not db.exists():
        print(f"octoBBS: no database at {db}", file=sys.stderr)
        return 1
    media = args.media_dir or db.parent / "media"
    out = args.out if args.out.is_absolute() else ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)

    folder, archive = build(db, media, out, args.name)
    print(f"database: {db} ({human(db.stat().st_size)})")
    print(f"folder:   {folder}  {human(tree_size(folder))}")
    print(f"archive:  {archive}  {human(archive.stat().st_size)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
