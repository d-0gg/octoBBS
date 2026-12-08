"""The local web server.  Binds loopback only; serves local files and SQLite."""

from __future__ import annotations

import mimetypes
import re
import sqlite3
import sys
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import catalog
from . import db
from . import view

CSP = (
    "default-src 'none'; "
    "style-src 'self'; "
    "script-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'none'; "
    "media-src 'none'; "
    "object-src 'none'; "
    "manifest-src 'none'; "
    "worker-src 'none'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

WEB_FILES = {
    "styles.css": ("text/css; charset=utf-8", "styles.css"),
    "app.js": ("application/javascript; charset=utf-8", "app.js"),
    "mascot.png": ("image/png", "mascot.png"),
    "fonts/VT323-Regular.woff2": ("font/woff2", "fonts/VT323-Regular.woff2"),
    "fonts/OFL.txt": ("text/plain; charset=utf-8", "fonts/OFL.txt"),
}

PAGE_SIZE = 40
CREDITS_PAGE_SIZE = 50
MAX_QUERY = 120


class Handler(BaseHTTPRequestHandler):
    server_version = "octoBBS"
    sys_version = ""
    db_path: Path
    media_dir: Path
    web_dir: Path
    quiet: bool = False

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        self._handle(head_only=False)

    def do_HEAD(self) -> None:  # noqa: N802 (http.server API)
        self._handle(head_only=True)

    def log_message(self, fmt: str, *args: Any) -> None:
        if not self.quiet:
            sys.stderr.write("octobbs: " + (fmt % args) + "\n")

    def _send(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        head_only: bool,
        cache: str = "no-store",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        if not head_only:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _html(self, status: int, text: str, head_only: bool) -> None:
        self._send(
            status,
            text.encode("utf-8"),
            "text/html; charset=utf-8",
            head_only=head_only,
        )

    def _handle(self, head_only: bool) -> None:
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            if path != "/" and path.endswith("/"):
                path = path.rstrip("/")
            if path.startswith("/static/"):
                self._static(path[len("/static/") :], head_only)
                return
            if path.startswith("/media/"):
                self._media(path[len("/media/") :], head_only)
                return
            if self.db_path is None or not self.db_path.exists():
                self._html(503, view.empty_library(), head_only)
                return
            conn = db.open_readonly(self.db_path)
            try:
                self._route(path, query, conn, head_only)
            finally:
                conn.close()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc(file=sys.stderr)
            self._html(
                500,
                "<!doctype html><html><body><pre>?INTERNAL ERROR.\nSee the local server log.</pre></body></html>",
                head_only,
            )

    def _route(
        self,
        path: str,
        query: dict[str, list[str]],
        conn: sqlite3.Connection,
        head_only: bool,
    ) -> None:
        meta = db.meta(conn)
        stats = db.stats(conn)
        catalogue = catalog.summary(self.catalog_path, stats["articles"])
        stats = {
            **stats,
            "catalog_total": catalogue["total"],
            "catalog_pending": catalogue["pending"],
        }
        groups = db.groups_with_counts(conn)

        if path == "/":
            self._html(200, view.home(meta, stats, groups), head_only)
            return
        if path == "/browse":
            self._html(200, view.browse(meta, stats, groups), head_only)
            return
        if path.startswith("/browse/"):
            key = path[len("/browse/") :]
            group = db.group_exists(conn, key)
            if not group:
                self._html(404, view.not_found(meta, stats), head_only)
                return
            page = _page_number(query)
            rows, total = db.group_articles(
                conn, key, PAGE_SIZE, (page - 1) * PAGE_SIZE
            )
            self._html(
                200,
                view.group_page(
                    meta, stats, group, rows, total, page, PAGE_SIZE
                ),
                head_only,
            )
            return
        if path == "/search":
            raw_query = (query.get("q") or [""])[0]
            clean = "".join(ch for ch in raw_query if ch.isprintable())[:MAX_QUERY]
            results = db.search(conn, clean, 60) if clean else []
            self._html(
                200,
                view.search_page(meta, stats, clean, results),
                head_only,
            )
            return
        if path.startswith("/article/"):
            title = path[len("/article/") :].replace("_", " ")
            article = db.article_by_title(conn, title)
            if not article:
                self._html(404, view.not_found(meta, stats), head_only)
                return
            article_groups = db.article_groups(conn, article["id"])
            related = db.related_links(conn, article["id"], 40)
            image = (
                db.image_for(conn, article["image_id"])
                if article["image_id"]
                else None
            )
            self._html(
                200,
                view.article_page(
                    meta, stats, article, article_groups, related, image
                ),
                head_only,
            )
            return
        if path == "/about":
            self._html(200, view.about(meta, stats, groups), head_only)
            return
        if path == "/credits":
            page = _page_number(query)
            total = db.credits_count(conn)
            images = db.credits(
                conn, CREDITS_PAGE_SIZE, (page - 1) * CREDITS_PAGE_SIZE
            )
            self._html(
                200,
                view.credits_page(
                    meta, stats, images, total, page, CREDITS_PAGE_SIZE
                ),
                head_only,
            )
            return
        self._html(404, view.not_found(meta, stats), head_only)

    def _static(self, name: str, head_only: bool) -> None:
        entry = WEB_FILES.get(name)
        if not entry:
            self._send(404, b"NOT FOUND\n", "text/plain; charset=utf-8", head_only=head_only)
            return
        content_type, relative = entry
        path = self.web_dir / relative
        try:
            data = path.read_bytes()
        except OSError:
            self._send(404, b"NOT FOUND\n", "text/plain; charset=utf-8", head_only=head_only)
            return
        cache = (
            "public, max-age=31536000, immutable"
            if name.startswith("fonts/")
            else "no-cache"
        )
        self._send(200, data, content_type, head_only=head_only, cache=cache)

    def _media(self, image_id: str, head_only: bool) -> None:
        if self.db_path is None or not self.db_path.exists():
            self._send(503, b"NO DATABASE\n", "text/plain; charset=utf-8", head_only=head_only)
            return
        if not re.fullmatch(r"[a-f0-9]{16}", image_id):
            self._send(404, b"NOT FOUND\n", "text/plain; charset=utf-8", head_only=head_only)
            return
        conn = db.open_readonly(self.db_path)
        try:
            image = db.image_for(conn, image_id)
        finally:
            conn.close()
        if not image:
            self._send(404, b"NOT FOUND\n", "text/plain; charset=utf-8", head_only=head_only)
            return
        filename = Path(image["filename"]).name
        if filename != image["filename"] or not re.fullmatch(
            r"[a-f0-9]{16}\.(jpg|png|gif|webp)", filename
        ):
            self._send(404, b"NOT FOUND\n", "text/plain; charset=utf-8", head_only=head_only)
            return
        path = self.media_dir / filename
        try:
            data = path.read_bytes()
        except OSError:
            self._send(404, b"NOT FOUND\n", "text/plain; charset=utf-8", head_only=head_only)
            return
        content_type = image["mime"] or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        self._send(
            200,
            data,
            content_type,
            head_only=head_only,
            cache="public, max-age=86400",
        )


def _page_number(query: dict[str, list[str]]) -> int:
    try:
        page = int((query.get("page") or ["1"])[0])
    except ValueError:
        page = 1
    return max(1, min(page, 10000))


def serve(
    db_path: str | Path,
    port: int = 8723,
    open_browser: bool = False,
    web_dir: str | Path | None = None,
    media_dir: str | Path | None = None,
    catalog_path: str | Path | None = None,
) -> None:
    db_path = Path(db_path).resolve()
    if not db_path.exists():
        raise FileNotFoundError(f"database not found: {db_path}")
    web_root = Path(web_dir) if web_dir else Path(__file__).resolve().parent.parent / "web"
    media_root = (
        Path(media_dir)
        if media_dir
        else db_path.parent / "media"
    )
    catalog_root = Path(catalog_path) if catalog_path else db_path.parent / "catalog.txt"
    conn = db.open_readonly(db_path)
    try:
        info = db.meta(conn)
        counts = db.stats(conn)
        conn.execute("SELECT COUNT(*) FROM articles_fts").fetchone()
    finally:
        conn.close()
    if not (1024 <= port <= 65535):
        raise ValueError("port must be between 1024 and 65535")

    handler = type(
        "OctobbsHandler",
        (Handler,),
        {
            "db_path": db_path,
            "media_dir": media_root,
            "web_dir": web_root,
            "catalog_path": catalog_root,
        },
    )
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError as error:
        raise RuntimeError(
            f"Cannot listen on 127.0.0.1:{port} ({error}). Try --port with another number."
        ) from error
    httpd.daemon_threads = True
    url = f"http://127.0.0.1:{port}/"
    print(f"octoBBS / {info.get('edition_label', 'LOCAL EDITION')}")
    print(f"  {counts['articles']:,} articles / {counts['images']:,} images / {counts['redirects']:,} aliases")
    print(f"  listening on {url} (loopback only)")
    print("  Ctrl+C to stop")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping octoBBS.")
    finally:
        httpd.server_close()
