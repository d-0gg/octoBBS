# octoBBS scope and counting method

`scope.json` is the committed scope contract. This document explains what the
full importer includes, what it leaves out, how it counts, and why the article
count is an estimate until the dump's first pass completes.

## What is in scope

The collection covers the English Wikipedia's fish and marine-life articles:

- fish, marine and freshwater: ray-finned fishes, sharks, rays, skates,
  chimaeras, lobe-finned fishes, hagfishes and lampreys;
- other marine animals: marine mammals, seabirds and marine reptiles, plus
  molluscs, crustaceans, cnidarians, echinoderms, sponges, tunicates and other
  marine invertebrates;
- algae and seaweed, including marine and freshwater groups;
- seagrasses.

The full import starts from these 16 category roots:

| Root category | Role |
| --- | --- |
| `Fish` | Parent tree for fish taxa and fish anatomy |
| `Actinopterygii` | Ray-finned fishes |
| `Chondrichthyes` | Sharks, rays, skates and chimaeras |
| `Sarcopterygii` | Coelacanths and lungfishes |
| `Agnatha` | Hagfishes and lampreys |
| `Marine fish` | Saltwater fish categories |
| `Freshwater fish` | Freshwater fish categories |
| `Marine animals` | Other marine animals |
| `Marine vertebrates` | Marine fish, mammals, reptiles and seabirds |
| `Marine invertebrates` | Molluscs, crustaceans, cnidarians, echinoderms and minor phyla |
| `Marine mammals` | Whales, dolphins, seals, sea otters and sirenians |
| `Seabirds` | Birds that feed at sea or nest on coasts |
| `Marine reptiles` | Sea turtles, sea snakes and marine iguanas |
| `Algae` | Algae, including freshwater and marine groups |
| `Seaweeds` | Macroalgae, including kelps |
| `Seagrasses` | Flowering marine plants |

These roots overlap deliberately. De-duplication removes the overlap. The
importer does not use a hand-written list of species; the category graph is
derived from the dump itself, so the exact set moves with Wikipedia.

## How the traversal works

1. **Stream the dump once.** Read every page from
   `enwiki-latest-pages-articles.xml.bz2`. Namespace 0 (articles) and namespace
   14 (categories) are stored in a temporary SQLite graph. For each page, the
   importer reads category declarations from the page's wikitext and stores
   page → category edges.
2. **Find the roots.** Match the 16 root names as namespace-14 pages. Missing
   roots are reported in `data/scope-report.json`; they are not silently
   invented.
3. **Breadth-first traversal.** Starting at each root, follow category members.
   When a member is itself a category and its name does not match a category
   exclusion, enqueue it up to `max_depth` (12). When a member is a namespace-0
   page, select it if it is not a redirect and its title does not match a title
   exclusion.
4. **Disambiguation and redirects.** Disambiguation pages are skipped during
   article parsing using the markers in `scope.json`. Redirects whose target is
   selected are stored as aliases and indexed for search. Redirects are not
   counted as articles.
5. **Article pass.** Stream the dump a second time, parse only selected page
   IDs, and write the final database. Cross-links are resolved only against
   articles actually present in the database. Links to anything else remain as
   visible, non-clickable offline text.
6. **Exact count.** `data/scope-report.json` records `articles_selected`,
   `categories_visited`, `categories_excluded`, `title_exclusions`,
   `roots_missing`, timings and dump size after pass 1, before article text is
   imported. That is the authoritative count for that dump.

`max_articles` is a safety cap of 150,000. If the traversal selects more, the
import stops with an error instead of building an unexpectedly broad database.
Tighten the roots or exclusions in `scope.json` before retrying.

## What is excluded

The scope deliberately excludes the surrounding commercial, cultural and
maintenance material, not the animals themselves:

- fisheries, fishing, aquaculture, fishkeeping, aquariums, seafood and cuisine;
- fish markets, fish processing, fish as food and fish dishes;
- people, zoologists, ichthyologists, marine biologists, organizations and
  museums;
- lists, indexes, outlines, timelines, glossaries and bibliographies;
- images, media, templates, portals, categories, drafts, modules and Wikipedia
  project pages;
- taxa named by…, species described in… and animals described in… categories;
- common-name glossary categories and categories that are really geographic
  partitions ("fish by country", "fish of the Atlantic Ocean", and similar).

Category exclusions are matched against the child category name after the
`Category:` prefix is removed. Title exclusions are matched against the
namespace-0 title. Both use case-insensitive regular expressions in
`scope.json`.

Taxonomic articles can mention fisheries or cuisine in their prose; that does
not exclude the species. The exclusion is about category/title scope, not about
removing every sentence on a permitted topic.

## Why the article count is an estimate

The plan reports **45,000–60,000 articles**. That is a planning range, not a
promise. It is based on published WikiProject reference counts, reduced for
overlap among the fish, marine-life, algae and seagrass trees:

| Reference | Count | Unit | Date | Source |
| --- | ---: | --- | --- | --- |
| WikiProject Fishes | 33,888 | articles | 2021-10-31 | <https://en.wikipedia.org/wiki/Wikipedia:WikiProject_Fishes> |
| Category:WikiProject Fishes articles | 44,905 | pages, including talk/maintenance | 2026-12-08 | <https://en.wikipedia.org/wiki/Category:WikiProject_Fishes_articles> |
| WikiProject Marine life | 10,332 | articles | 2021-10-31 | <https://en.wikipedia.org/wiki/Wikipedia:WikiProject_Marine_life> |
| Category:WikiProject Algae articles | 5,951 | pages, including talk | 2026-12-08 | <https://en.wikipedia.org/wiki/Category:WikiProject_Algae_articles> |
| WikiProject Cephalopods | 1,091 | articles | 2026-12-08 | <https://en.wikipedia.org/wiki/Wikipedia:WikiProject_Directory/Science,_technology,_and_engineering_WikiProjects> |

The units differ (articles versus all pages in a WikiProject category), so the
sum is not an article count. The importer's category traversal and
de-duplication produce the real number. The sample's 42 canonical pages are a
review aid, not a statistical sample of the full count.

## De-duplication and offline links

- A page is identified by its page ID; titles are additionally normalized
  (underscores/spaces collapsed, case-folded) to catch duplicate redirect paths.
- Category overlap is collapsed through `article_groups`.
- Redirect aliases resolve to the target article and are included in the FTS5
  `aliases` column, so a common or historical name can find the canonical page.
- A cross-link becomes a local `<a>` only when its target article is in the
  database. Otherwise it is rendered as offline text with a tooltip, not as a
  broken link.
- Every article keeps its English Wikipedia revision ID, revision timestamp,
  source URL and CC BY-SA 4.0 attribution. Every stored image keeps its author
  credit, licence name, licence URL and source file page.

## Images

The default import requests up to 20,000 lead images. A file is stored only if
all of the following survive the licence check:

- the licence is CC0, public domain, CC BY, or CC BY-SA;
- the licence has a usable URL (or a known CC0/public-domain fallback URL);
- a named author or attribution is present;
- the source file page URL is available.

Non-free, fair-use, CC BY-NC and CC BY-ND files are rejected. Images are
downloaded at thumbnail width 640, capped at 3 MiB each, and stored under
`data/media/` with a content-hash filename. Use `--images none` to skip the
image pass entirely.

Image licences are separate from the article text licence. The credits screen
and each article plate display both the credit and the source file page.

## Disk budget

The figures below come from `python3 octobbs.py plan` in this workspace on
2026-12-08. They are estimates for the current English Wikipedia dump, not
measured import results:

| Stage | Estimate |
| --- | ---: |
| Compressed dump download | 24.2 GiB (26,008,885,529 bytes) |
| Temporary category graph | 2.5–4.0 GiB |
| Final text + FTS5 | 1.3–3.1 GiB |
| Optional 20,000 images | about 2.3 GiB |
| Peak during import | about 33.6 GiB |
| After deleting dump and temp DB | about 5.4 GiB |

The final database size scales with the exact article count and article length;
the image figure depends on how many lead images pass the licence gate. The
import performs `VACUUM`, so it needs working free space in addition to the
final database.

## What has and has not been run

The sample was built from live revisions and read in the browser. The dump
importer was validated on a small XML fixture earlier in the project (four
articles, one disambiguation skipped, redirect alias preserved, a cross-link
resolved). The **full 24.2 GiB download and full category traversal have not
been run** in this workspace. They are waiting for explicit approval after the
plan review.

The Q4OS run is also unverified. See [README.md](README.md#tested-and-unverified)
for the complete test record.
