#!/usr/bin/env python3
"""octoBBS command line: serve the local edition, build the sample, plan/import."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    # PyInstaller build: the web pages and the database sit beside the program.
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent

from octobbs import __version__  # noqa: E402
from octobbs.server import serve  # noqa: E402

DUMP_DEFAULT = ROOT / "data/dumps/enwiki-latest-pages-articles.xml.bz2"


def _default_db() -> Path:
    full = ROOT / "data/octobbs.db"
    sample = ROOT / "data/sample.db"
    return full if full.exists() else sample


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="octobbs.py",
        description="octoBBS: a local-only, offline encyclopedia of fish and marine life.",
    )
    parser.add_argument("--version", action="version", version=f"octoBBS {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_parser = sub.add_parser("serve", help="run the local server on 127.0.0.1")
    serve_parser.add_argument("--db", type=Path, default=None, help="SQLite database to serve")
    serve_parser.add_argument("--port", type=int, default=8723, help="loopback port (default 8723)")
    serve_parser.add_argument("--open", action="store_true", help="open the page in a browser")
    serve_parser.add_argument("--media-dir", type=Path, default=None)

    sample_parser = sub.add_parser(
        "sample", help="rebuild the clearly labelled sample (needs network once)"
    )
    sample_parser.add_argument("--db", type=Path, default=ROOT / "data/sample.db")
    sample_parser.add_argument("--media-dir", type=Path, default=ROOT / "data/media")

    plan_parser = sub.add_parser(
        "plan", help="report scope, article estimate and disk use; downloads nothing"
    )
    plan_parser.add_argument("--scope", type=Path, default=ROOT / "scope.json")
    plan_parser.add_argument("--images", choices=["free", "none"], default="free")
    plan_parser.add_argument("--max-images", type=int, default=20000)
    plan_parser.add_argument("--plan-file", type=Path, default=ROOT / "data/import-plan.json")

    import_parser = sub.add_parser(
        "import", help="import the full dump after reviewing the plan and passing --approve"
    )
    import_parser.add_argument("--approve", action="store_true", help="approve the plan and download/import")
    import_parser.add_argument("--scope", type=Path, default=ROOT / "scope.json")
    import_parser.add_argument("--dump", type=Path, default=None, help="use an existing dump file")
    import_parser.add_argument("--db", type=Path, default=ROOT / "data/octobbs.db")
    import_parser.add_argument("--media-dir", type=Path, default=ROOT / "data/media")
    import_parser.add_argument("--work-db", type=Path, default=ROOT / "data/scope-work.sqlite")
    import_parser.add_argument("--plan-file", type=Path, default=ROOT / "data/import-plan.json")
    import_parser.add_argument(
        "--scope-report", type=Path, default=ROOT / "data/scope-report.json"
    )
    import_parser.add_argument("--images", choices=["free", "none"], default="free")
    import_parser.add_argument("--max-images", type=int, default=20000)
    import_parser.add_argument("--keep-work-db", action="store_true")

    catalog_parser = sub.add_parser(
        "catalog", help="write the plain-text catalogue of every wanted article"
    )
    catalog_parser.add_argument("--db", type=Path, default=None)
    catalog_parser.add_argument("--file", type=Path, default=ROOT / "data/catalog.txt")
    catalog_parser.add_argument(
        "--add",
        action="append",
        metavar="TITLE",
        help="add a title to the list without downloading it",
    )
    catalog_parser.add_argument(
        "--pending", action="store_true", help="list the titles not downloaded yet"
    )

    fetch_parser = sub.add_parser(
        "fetch", help="download ONE article on request; the only command that uses the network"
    )
    fetch_parser.add_argument("title", nargs="?", help="English Wikipedia article title")
    fetch_parser.add_argument(
        "--next", action="store_true", help="fetch the first pending catalogue title"
    )
    fetch_parser.add_argument(
        "--force", action="store_true", help="re-download a title already stored"
    )
    fetch_parser.add_argument("--db", type=Path, default=None)
    fetch_parser.add_argument("--media-dir", type=Path, default=None)
    fetch_parser.add_argument("--file", type=Path, default=ROOT / "data/catalog.txt")

    args = parser.parse_args(argv)

    if args.command == "serve":
        db_path = args.db or _default_db()
        if not db_path.exists():
            print(
                f"octoBBS: no database at {db_path}\n"
                "Build the included sample first: python3 octobbs.py sample\n"
                "Or run the full import plan:      python3 octobbs.py plan",
                file=sys.stderr,
            )
            return 1
        try:
            serve(
                db_path,
                port=args.port,
                open_browser=args.open,
                web_dir=ROOT / "web",
                media_dir=args.media_dir or db_path.parent / "media",
            )
        except (FileNotFoundError, RuntimeError, ValueError) as error:
            print(f"octoBBS: {error}", file=sys.stderr)
            return 1
        return 0

    if args.command == "sample":
        from octobbs.sample import build_sample

        try:
            build_sample(args.db, args.media_dir)
        except Exception as error:  # network/API failure
            print(f"octoBBS sample failed: {error}", file=sys.stderr)
            return 1
        return 0

    if args.command == "plan":
        from octobbs.dump import load_scope, print_plan, scope_plan

        scope = load_scope(args.scope)
        plan = scope_plan(scope, args.images, args.max_images, args.plan_file)
        print_plan(plan)
        return 0

    if args.command == "import":
        from octobbs.dump import run_import

        return run_import(
            scope_path=args.scope,
            dump_path=args.dump or DUMP_DEFAULT,
            db_path=args.db,
            media_dir=args.media_dir,
            work_db_path=args.work_db,
            plan_path=args.plan_file,
            scope_report_path=args.scope_report,
            images=args.images,
            max_images=args.max_images,
            approve=args.approve,
            keep_work_db=args.keep_work_db,
        )

    if args.command == "catalog":
        from octobbs import catalog
        from octobbs.db import open_readonly

        db_path = args.db or _default_db()
        if not db_path.exists():
            print(f"octoBBS: no database at {db_path}", file=sys.stderr)
            return 1
        conn = open_readonly(db_path)
        try:
            added = 0
            for title in args.add or []:
                if catalog.append(args.file, title):
                    added += 1
                    print(f'added "{title}" to {args.file}')
            seeded = catalog.seed(args.file, conn)
            loaded = conn.execute("SELECT COUNT(*) AS n FROM articles").fetchone()["n"]
            counts = catalog.summary(args.file, loaded)
            listing = catalog.pending(args.file, conn) if args.pending else []
        finally:
            conn.close()
        print(
            f"catalogue: {counts['total']:,} titles / {counts['loaded']:,} downloaded "
            f"/ {counts['pending']:,} pending"
        )
        print(f"  file: {args.file}")
        if seeded:
            print(f"  {seeded:,} title(s) taken from the database")
        for title in listing:
            print(f"  - {title}")
        return 0

    if args.command == "fetch":
        from octobbs import catalog
        from octobbs.db import open_readonly
        from octobbs.fetch import fetch_one

        db_path = args.db or _default_db()
        if not db_path.exists():
            print(f"octoBBS: no database at {db_path}", file=sys.stderr)
            return 1
        media_dir = args.media_dir or db_path.parent / "media"
        conn = open_readonly(db_path)
        try:
            catalog.seed(args.file, conn)
            title = args.title
            if args.next:
                queue = catalog.pending(args.file, conn)
                if not queue:
                    print("catalogue is complete: nothing pending")
                    return 0
                title = queue[0]
        finally:
            conn.close()
        if not title:
            parser.error("fetch needs a title, or --next")
        try:
            result = fetch_one(db_path, media_dir, title, force=args.force)
        except RuntimeError as error:
            print(f"octoBBS fetch: {error}", file=sys.stderr)
            return 1
        if result.get("skipped"):
            print(f'"{result["title"]}" is already downloaded ({result["reason"]})')
        else:
            catalog.append(args.file, result["title"])
            extras = ", image stored" if result["image"] else ""
            if result["relinked"]:
                extras += f", {result['relinked']} earlier links now resolve"
            print(
                f'fetched "{result["title"]}": {result["words"]:,} words, '
                f'{result["links_resolved"]:,}/{result["links"]:,} links local, '
                f'{result["aliases"]} aliases{extras}'
            )
        conn = open_readonly(db_path)
        try:
            loaded = conn.execute("SELECT COUNT(*) AS n FROM articles").fetchone()["n"]
            counts = catalog.summary(args.file, loaded)
        finally:
            conn.close()
        print(
            f"catalogue: {counts['total']:,} titles / {counts['loaded']:,} downloaded "
            f"/ {counts['pending']:,} pending"
        )
        return 0

    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
