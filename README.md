# octoBBS

A local-only, offline encyclopedia of fish and marine life, read through one
CRT terminal. No accounts, no hosted service, no telemetry, no remote
fonts or CDN assets, and no runtime network calls.

The included sample build is **42 real English Wikipedia articles** with **39
credited images**, a full-text index, redirect aliases and offline cross-links.
It is labelled **SAMPLE** in the header and in the status line. The full
collection is a separate, approval-gated import.

## Requirements

- Python 3.9 or newer, standard library only.
- SQLite built with FTS5 (included in the SQLite shipped with current macOS and
  Q4OS/Debian Python packages).
- About 20 MB for the sample; see [Full import](#full-import) for the full
  collection budget.
- A browser on the same machine. The server binds only to loopback.

No Node, npm, Bun, Cloudflare account or web deployment is used.

### Check the interpreter and FTS5

```sh
python3 --version
python3 - <<'PY'
import sqlite3
print("sqlite", sqlite3.sqlite_version)
c = sqlite3.connect(":memory:")
c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
print("FTS5 OK")
PY
```

If the second check fails, install a Python build whose SQLite has FTS5. On
Q4OS/Debian the distribution `python3` and `libsqlite3-0` packages normally
provide it. On macOS, the system Python 3.9.6 was used for the tests below.

## Quick start

From this folder:

```sh
python3 octobbs.py sample       # one-time network fetch of the sample
python3 octobbs.py serve --open
```

`serve` prints the loopback URL, normally <http://127.0.0.1:8723/>. If
`--open` does not launch a browser, open that URL yourself. Stop the server
with Ctrl+C.

The sample command fetches live Wikipedia revision text and lead images through
the Wikimedia API, parses it with the same parser used by the full importer, and
writes `data/sample.db` and `data/media/`. It requires a network connection the
first time. After that, `serve` needs no network.

To rebuild the sample:

```sh
python3 octobbs.py sample
```

To serve a full database once you have one:

```sh
python3 octobbs.py serve --db data/octobbs.db --open
```

Without `--db`, `serve` uses `data/octobbs.db` if it exists, otherwise
`data/sample.db`.

### Q4OS Linux

Q4OS is Debian-based. A normal install is enough:

```sh
sudo apt update
sudo apt install python3
cd /path/to/octobbs
python3 --version
python3 octobbs.py sample
python3 octobbs.py serve --open
```

If `--open` has no desktop association, run `python3 octobbs.py serve` and open
<http://127.0.0.1:8723/> in the browser. There are no Python packages to install
and no virtual environment requirement. If you use a minimal Q4OS install, make
sure `python3` and the SQLite shared library are present; the FTS5 check above
is the definitive test.

The Q4OS path has **not** been exercised on a Q4OS machine in this workspace.
The code uses only the standard library and loopback sockets, and avoids
platform-specific paths, but that is not the same as a Q4OS test. See
[Tested and unverified](#tested-and-unverified).

The full-import commands in [Full import](#full-import) are identical on Q4OS
and macOS once the Python/FTS5 check passes.

### macOS

The system Python is sufficient:

```sh
cd /path/to/octobbs
/usr/bin/python3 --version
/usr/bin/python3 octobbs.py sample
/usr/bin/python3 octobbs.py serve --open
```

If the system Python is older than 3.9 or lacks FTS5, install Python 3.9+ from
python.org. Homebrew is not required. The project was run on macOS with Python
3.9.6 and SQLite 3.54.0.

## Using the terminal

| Input | Action |
| --- | --- |
| Up / Down | Move the selection bar |
| Enter | Open the selected file |
| Esc | Go back, or return home when there is no local history |
| `/` | Focus search, or open Search when the page has no search field |
| Mouse | Hover to select; click to open |
| Tab | Move browser focus; the same selection follows |

The home menu is deliberately short: **Browse** and **Search**. About, licences and credits live behind the ABOUT link in the header, so the front screen stays as bare as the machine it imitates.
Browse has 16 documented groups. Search covers article titles, common names,
scientific names and imported redirect aliases through SQLite FTS5. Article
pages keep their internal links only when the target is in the local database;
links that were not imported are shown as non-clickable offline text. Every
article footer gives its Wikipedia revision, revision date, text licence and
source URL. Every plate gives its author credit, image licence and source file
page. The **Credits** screen lists all locally stored plates.

The header badge is **SAMPLE** for the sample and **LOCAL** for a full import.
The home screen also says `SAMPLE COLLECTION / REVIEW ONLY / NOT THE FULL
IMPORT`, so a screenshot cannot reasonably be mistaken for the full archive.

## Full import

This is intentionally a separate, explicit step. Review the sample first.

### 1. Report the scope and budget

```sh
python3 octobbs.py plan
```

`plan` performs one HEAD request for the current dump metadata. It downloads
none of the dump. It writes `data/import-plan.json` and prints the result. The
values below are what this workspace reported on 2026-12-08:

| Item | Reported |
| --- | --- |
| Scope roots | 16 documented Wikipedia categories |
| Article estimate | **45,000–60,000** after de-duplication |
| Dump | `enwiki-latest-pages-articles.xml.bz2`, **24.2 GiB** (26,008,885,529 bytes) |
| Temporary scope database | 2.5–4.0 GiB |
| Final text + FTS5 database | 1.3–3.1 GiB |
| Optional images | up to 20,000 free-licensed files, about 2.3 GiB |
| Peak disk during import | about **33.6 GiB** |
| Installed after deleting the dump and temp DB | about **5.4 GiB** |
| Free disk at plan time | about 93 GiB |

The article count is an estimate until pass 1 runs. The importer prints the
exact selected count after building the category graph and writes it to
`data/scope-report.json` **before** it imports article text. The dump and
temporary scope database can be deleted after a successful import. Keep enough
free space for SQLite `VACUUM` during finalisation.

The current dump is <https://dumps.wikimedia.org/enwiki/latest/enwiki-latest-pages-articles.xml.bz2>.
The exact URL, byte count, roots, exclusions and reference counts are in
[`scope.json`](scope.json) and [`SCOPE.md`](SCOPE.md).

### 2. Approve the import

```sh
python3 octobbs.py import --approve
```

Without `--approve`, `import` only reprints the plan and exits with status 2;
it does not create `data/dumps/` or download anything. The `--approve` flag is
the approval gate. There is no background download: the command streams the
dump and reports progress.

What happens, in order:

1. HEAD-check the dump and print the plan again.
2. Download to `data/dumps/enwiki-latest-pages-articles.xml.bz2.part`, resuming
   with an HTTP Range request on a later run, then rename to `.bz2`.
3. Pass 1 streams the dump and builds a temporary category graph in
   `data/scope-work.sqlite`. This is the slow, high-disk pass.
4. Traverse the 16 roots breadth-first, apply the documented exclusions, and
   write the exact article list and `data/scope-report.json`.
5. Pass 2 streams the dump again and parses only selected articles, preserving
   redirects and resolving local cross-links.
6. Optionally fetch lead images through the Wikimedia API. Only images with a
   permitted free licence, a named author/attribution and a licence URL are
   kept; each is stored locally with its credit and source page.
7. Build the FTS5 index, write metadata, `VACUUM`, and atomically replace
   `data/octobbs.db`. The temporary scope database is removed unless
   `--keep-work-db` is used.

Useful options:

```sh
python3 octobbs.py import --approve --images none
python3 octobbs.py import --approve --max-images 5000
python3 octobbs.py import --approve --dump /path/to/existing/dump.bz2
python3 octobbs.py import --approve --keep-work-db
```

Use `--images none` for the smallest and fastest import. Use `--db` to build a
different database path.

If the import is interrupted, run the same command again; the download resumes
and the import is rebuilt from the start. The sample is not touched by a full
import.

### 3. Serve the full edition

```sh
python3 octobbs.py serve --db data/octobbs.db --open
```

Then disconnect the network and continue browsing. The app has no runtime
fetch path.

## Offline design

- `serve` binds `127.0.0.1` only, never `0.0.0.0`.
- The HTML loads `styles.css`, `app.js`, the local VT323 WOFF2 and local media
  from the same loopback origin.
- A strict Content-Security-Policy sets `default-src 'none'`, `connect-src
  'none'`, and allows only same-origin styles, scripts, fonts and images.
- No remote font, JavaScript CDN, analytics, telemetry, service worker or
  external API is referenced by the served pages.
- `serve` imports only the server, view, database and local art modules. The
  network importer (`octobbs.dump` / `octobbs.importers`) is imported only by
  the explicit `sample`, `plan` and `import` commands. There is no background
  refresh.
- External links in article attribution and image credits are ordinary links
  for a reader who chooses to open them online; the app does not fetch them.
- The server is a local process, not a deployment. There is no remote endpoint,
  account system, cookie, session or database credential.

The served page's network panel should show only `127.0.0.1` requests after the
server starts. See [Tested and unverified](#tested-and-unverified) for exactly
what was observed.

## Project layout

```
octobbs.py              CLI: serve / sample / plan / import
octobbs/
  server.py             loopback HTTP server, CSP, static/media routes
  view.py               server-rendered terminal pages
  db.py                 SQLite schema, Builder, FTS5 queries
  wikitext.py           conservative wikitext -> safe HTML parser
  taxonomy.py           16 browse groups and rule-based classifier
  sample.py             sample builder (network, one-time)
  dump.py               approval-gated full dump importer (network)
  importers.py          Wikimedia API, licence gate, image storage (network)
  art.py                original octopus/fish/magnifier pixel art
scope.json              documented roots, exclusions, estimates
web/
  styles.css            slate CRT, menu tones, scanlines, article prose
  app.js                Up/Down/Enter/Esc//, mouse selection
  favicon.svg           local octopus mark
  fonts/                vendored VT323 + OFL licence
data/                   generated sample/full databases, media and reports
README.md
SCOPE.md                documented import scope and counting method
CONSTRAINTS.md          design constraints and verification record
LICENSE                 MIT for the code; content/assets notes
```

`data/` is generated and ignored by git. `scope.json` is the committed scope
contract.

## Tested and unverified

**Tested in this workspace (macOS, Python 3.9.6, SQLite 3.54.0, packaged
Chromium):**

- Sample build: 42 articles, 39 licensed images, 560 redirect aliases, 8,474
  stored links (140 resolved to local articles), 16 groups, about 5.1 MB DB.
- FTS5 searches for `octopus`, `shark`, `Mola mola`, `seagrass`, `whale`,
  `Aurelia`, `clown fish` and `Danio rerio` returned the expected top results.
- Home Up/Down moved the solid selection bar; Enter opened Search; Esc returned
  home; Enter on a search result opened an article; Down selected a linked
  article; `/` reached Search when the key event reached the page.
- Search form submission, article rendering, plate credit rendering and the
  related-links area were exercised in the browser.
- The server answered on `127.0.0.1:8723` only (`lsof` confirmed no other
  listener address), with CSP and `Cache-Control` headers.
- The plan reported the current dump and wrote `data/import-plan.json`.
  `import` without `--approve` returned status 2 and downloaded nothing.

**Not verified:**

- **Q4OS was not available.** The Q4OS instructions above are documented, not
  executed. The code is standard-library Python and loopback-only, but a Q4OS
  smoke test remains for you to run.
- **The full 24.2 GiB download and import were not started.** This is waiting
  for your explicit approval. The 45,000–60,000 article range and disk figures
  are estimates; only the scope pass produces the exact count.
- **A real network-disconnect test was not performed** (that would have changed
  this machine's networking). The served-page network log contained only
  `127.0.0.1` requests, and the serve path imports no network module, but
  disconnect-and-reload is the final user check.
- **A physical `/` key press was not delivered by the preview harness** after
  navigation; the same handler was verified with a page key event. A normal
  browser should deliver it. If a browser intercepts `/` for its own quick
  find, use the Search menu or click the search line.
- **The browser preview panel was very narrow (191 CSS pixels)** for the later
  visual checks, so desktop screenshots were taken before that resize and the
  narrow layout was checked by computed geometry. The desktop and 390px layouts
  reported no horizontal overflow; very narrow behavior is covered by a
  dedicated fallback.

## Licences

- Code: MIT. See [LICENSE](LICENSE).
- Article text: English Wikipedia, CC BY-SA 4.0, with per-article revision and
  source attribution.
- Images: per-file free licences only (CC0, public domain, CC BY, CC BY-SA),
  with author/credit, licence URL and source file page stored and displayed.
- VT323 font: SIL Open Font License 1.1, vendored at
  `web/fonts/VT323-Regular.woff2` with `web/fonts/OFL.txt`.

octoBBS is not affiliated with the Wikimedia Foundation.

## Catalogue and one-at-a-time fetching

`data/catalog.txt` is the plan: one English Wikipedia article title per line, in
plain text, with `#` notes allowed. It is seeded from every article already in
the database, so the count starts at what is on disk, and it grows only when you
add to it.

```sh
python3 octobbs.py catalog                  # write/refresh it, show progress
python3 octobbs.py catalog --pending        # titles not downloaded yet
python3 octobbs.py catalog --add "Vampire squid"
python3 octobbs.py fetch "Barreleye"        # download exactly this one
python3 octobbs.py fetch --next             # download the first pending title
```

`fetch` is the only command that touches the network, and it downloads a single
article per call: revision text, its free-licensed lead image, redirect aliases
and its links (which are resolved against what is already stored, and which
re-resolve earlier off-site mentions of the new title). Browsing, reading and
search stay offline. While titles are pending the home screen reads
`N OF M DOWNLOADED` instead of `N FILES`.

The catalogue is copied into the desktop bundles, so a bundled edition can be
grown the same way — point `fetch` at its database.

## Desktop bundles

Build a macOS `.app` and a portable Linux folder from a finished database:

```sh
python3 tools/package.py --db data/octobbs.db
```

Both bundles carry their own copy of the code, `web/` and the database, so they
need nothing but Python 3.9+ with SQLite FTS5. `octobbs.sh` checks for both and
prints the `apt` line to run when one is missing. Outputs land in `dist/`:

- `dist/octoBBS.app` — double-click on macOS. It serves on 127.0.0.1:8723 and
  opens a browser; logs go to `~/Library/Logs/octoBBS.log`.
- `dist/octoBBS-linux/` plus `dist/octoBBS-linux-<version>.tar.gz` — run
  `./octobbs.sh`; `octobbs.desktop` and `octobbs.png` add a menu entry (see
  `INSTALL.txt` in the folder). Copy the folder anywhere; the launcher finds
  its own data.
- `dist/octoBBS-windows/` plus `dist/octoBBS-windows-<version>.zip` — run
  `octobbs.bat` or `octoBBS.exe`. It needs no Python; Windows shows an
  unsigned-publisher warning, so use "More info", then "Run anyway".

`tools/freeze.py` packs the same folder with PyInstaller so the target machine
needs no Python at all. It builds the Windows executable:

```sh
python -m pip install pyinstaller
python tools/freeze.py --target windows --db data/sample.db --out dist
```

Output: `dist/octoBBS-windows/` with `octoBBS.exe` and `octobbs.bat`, plus
`dist/octoBBS-windows-<version>.zip`, icon from `web/octobbs.ico`. The
`windows` job in `.github/workflows/bundles.yml` builds this on a Windows runner
and starts the program to check the pages before it uploads the file.

PyInstaller does not cross-compile: run it on the system you build for. Use
`--target linux` for a Linux folder with no Python, but that path is **not
tested**: a first attempt from a Linux runner loaded two different SQLite
libraries and failed with `disk I/O error` when it opened the database.

The tool refuses a database whose edition is `sample`, so a release cannot ship
the sample by accident. `--smoke --out dist-smoke` overrides that for a layout
test and keeps the test artefacts out of `dist/`.
