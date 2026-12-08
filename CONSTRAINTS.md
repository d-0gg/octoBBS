# octoBBS constraints and verification record

This file records the non-negotiable constraints and what was actually
exercised. It is deliberately separate from the feature description so an
untested claim cannot hide in a quick-start paragraph.

## Product constraints

| Constraint | Implementation |
| --- | --- |
| Local only, no hosted deployment | Python standard-library HTTP server on this computer; no Sites/Cloudflare/Worker deploy. |
| Offline after import | Server reads SQLite and local files only; no runtime remote fetch. |
| Loopback only | Binds `127.0.0.1`; port 8723 by default, configurable. |
| No accounts, telemetry, cookies | No auth, analytics, session or cookie code. |
| No remote fonts, CDN assets | VT323 WOFF2 and OFL text are vendored under `web/fonts/`; CSS/JS/favicon are local. |
| Lightweight for Q4OS | Python 3 stdlib only; no npm/Node/Bun; one process; SQLite FTS5. |
| Full-text search | SQLite FTS5 index over title, aliases, scientific name and plain text. |
| Common and scientific names | FTS fields plus redirect aliases; verified with `octopus`, `Mola mola`, `clown fish`, `Danio rerio`, `Aurelia`. |
| Browse by group | 16 documented groups in `taxonomy.py`; browse and group pages. |
| Follow local links | Only resolved targets become anchors; unresolved targets render as offline text. |
| Keyboard throughout | Up/Down selection, Enter open, Esc back, `/` search; Tab follows links. |
| Mouse | Hover selects, click opens; anchors remain normal links. |
| CRT look | Slate-blue tube, off-white ink, six menu tones (gold, salmon, lilac, pink, lime, butter), scanline overlay, vignette, dotted rules, solid paper selection bar, local VT323. |
| Sample first | `data/sample.db` is the default if no full DB exists; header badge and home note say SAMPLE. |
| Approval gate | `plan` downloads nothing; `import` without `--approve` exits 2; only `--approve` starts the download. |
| Attribution | Per-article revision/source/licence footer; per-image credit/licence/source; credits screen. |
| Images only with preserved licences | CC0/PD/CC BY/CC BY-SA only; author + licence URL + source page required; NC/ND/non-free rejected. |
| Repeatable import | Two-pass dump importer, documented scope, resumable download, deterministic database replacement. |
| Deduplicate | Page IDs, normalized titles, category overlap, redirect aliases. |
| No silent network in serve | CLI lazily imports `sample`/`dump`; `serve` imports server/view/db/art only. |

## Runtime boundary

The served process:

```text
octobbs.py serve
  -> octobbs.server
       -> octobbs.db      (sqlite3, urllib.parse for URL encoding)
       -> octobbs.view    (html, urllib.parse)
            -> octobbs.art
            -> octobbs.taxonomy
            -> octobbs.db.article_href
```

It does **not** import `octobbs.dump`, `octobbs.importers` or
`octobbs.sample`. Those are loaded only by the explicit `sample`, `plan` and
`import` commands. The browser page loads only same-origin CSS, JS, WOFF2 and
media.

CSP:

```text
default-src 'none';
style-src 'self';
script-src 'self';
img-src 'self' data:;
font-src 'self';
connect-src 'none';
media-src 'none';
object-src 'none';
manifest-src 'none';
worker-src 'none';
base-uri 'none';
form-action 'self';
frame-ancestors 'none'
```

Additional headers: `Referrer-Policy: no-referrer`,
`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Cross-Origin-Opener-Policy: same-origin`, restrictive `Permissions-Policy`.
HTML is `Cache-Control: no-store`. CSS/JS use `no-cache`; fonts are immutable.
There are no cookies and no `Set-Cookie` headers.

## Data and security constraints

- SQLite is opened read-only for the server (`mode=ro`, `PRAGMA query_only`).
- All SQL uses bound parameters; FTS queries are sanitized into quoted prefix
  terms with a token limit.
- Article titles in URLs are percent-decoded then matched with a bound query.
- Static files are served from an explicit allowlist, not a directory walk.
- Media IDs must match `[a-f0-9]{16}`; filenames must be a content hash plus an
  allowed image extension; path components are rejected.
- Media MIME types are stored from the detected file signature at import time.
- Article HTML is escaped by the parser; wikitext is not inserted as raw HTML.
- External attribution links use `rel="noopener noreferrer"` and `target="_blank"`.
- No administrator privilege, system service, launch agent or firewall change is
  required to run the app.
- The bundled dump and database are local data; the importer sends a normal
  Wikimedia User-Agent and no user identifiers.

## Licence constraints

- Code: MIT (see `LICENSE`).
- Article text: CC BY-SA 4.0 with revision, date, source URL and licence link
  on every article.
- Images: per-file licence only; each plate and the credits screen show credit,
  licence and source file page. Rejected files are not stored.
- Font: SIL Open Font License 1.1, with the licence text vendored.
- octoBBS is not affiliated with the Wikimedia Foundation.

## Verification record

### Exercised

- Python compilation of all project modules.
- Sample build against live Wikipedia: **42 articles, 39 licensed images, 560
  redirect aliases, 8,474 links, 140 resolved local links, 16 groups**, DB about
  5.1 MB, media about 11 MB.
- SQLite FTS5 queries for common names, scientific names and aliases:
  `octopus`, `shark`, `Mola mola`, `seagrass`, `whale`, `Aurelia`,
  `clown fish`, `Danio rerio`.
- Home selection with Up/Down; Enter opening Search; Esc returning home; Down
  selecting a related article; Enter opening it; Esc back.
- Search form GET, result selection, article rendering, plate caption,
  breadcrumb, related links, credits and about pages by direct request.
- `/` handler when a page key event is delivered (synthetic event because the
  preview harness did not deliver a physical slash after navigation).
- Mouse hover selection and anchor activation (the row's click handler and
  standard links; the 191px preview harness mis-targeted physical pointer
  coordinates, so synthetic pointer events were used for the final check).
- Server bind confirmed by `lsof` as `127.0.0.1:8723` only.
- HTTP headers confirmed: CSP, no-store HTML, no-cache CSS/JS, security headers.
- Plan output and `data/import-plan.json`: 16 roots, 45,000–60,000 articles,
  26,008,885,529-byte dump, 33.6 GiB peak, 5.4 GiB installed after cleanup.
- `import` without `--approve`: exit status 2, no dump directory created.
- Miniature dump fixture (from earlier validation): 4 articles, 1 disambiguation
  skipped, redirect alias preserved, a cross-link resolved, FTS query works.

### Not exercised

- **Q4OS**: no Q4OS machine was available. The README gives the Q4OS commands;
  they are not a substitute for running them there.
- **Full 24.2 GiB import**: intentionally not started. The full article count
  and actual disk use remain unknown until the scope pass. Approval is pending.
- **Physical network disconnect**: not performed, because it would alter this
  machine's networking. Runtime source has no remote fetch path, and observed
  page traffic was loopback only.
- **Physical `/` key in the preview harness**: the handler was verified with a
  page event; the packaged preview did not deliver the slash after navigation.
- **A wide visual pass after the preview panel narrowed to 191 CSS px**: desktop
  screenshots were taken before that resize. Geometry checks at 390 CSS px and
  the 192px panel width showed no horizontal overflow; the narrow fallback is
  present.
- **Q4OS launch of the default browser with `--open`**: `webbrowser.open` is
  environment-dependent; the URL is printed as a fallback.
- **Windows**: not a target and not tested.

## Performance envelope

- Startup is a single Python process; `serve` performs one quick metadata/count
  read and starts listening immediately.
- Search is FTS5 with a hard result limit of 60; browse pages are paginated at 40
  articles; credits at 50 images.
- No build step, no bundler, no npm install, no runtime module fetching.
- The sample database is about 5.1 MB; a full database is estimated at 1.3–3.1
  GiB of text/FTS plus optional images.
- The server is threaded for local browser requests; it is not intended for
  multi-user or public exposure.

## Deliberate non-goals

- Editing or annotating Wikipedia content locally.
- Mirroring non-free images or media.
- Reproducing templates, tables, infoboxes or citation apparatus pixel-for-pixel.
- Hosting, sharing, accounts, sync or public access.
- Downloading the dump before an explicit approval.
- Providing a desktop-native window; the UI is a local browser page because a
  browser is available on both target systems without adding a GUI toolkit.
