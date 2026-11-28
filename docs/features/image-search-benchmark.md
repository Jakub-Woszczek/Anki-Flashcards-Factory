# Experimental image-search benchmark

Added 2026-11-27 on `experiment/image-search-benchmark`. This is an explicitly
invoked research tool, separate from image authoring or note-type migration.

Updated 2026-11-28: new runs use **Unsplash and Pixabay only**, five images per
search, previously unseen words, and optional genuine local-Llama query
preparation. The first four-provider/three-image run remains historical evidence.

## Scope and access

`python -m tools.image_benchmark` compares Unsplash and Pixabay on a reproducible
sample from `Basic [reverse+audio+image]`. Commons and Openverse were excluded
from further benchmarks following the owner's visual review. Their old snapshots
can still be rendered with the historical provider set.
Pexels is excluded at the owner's request while new API key issuance is paused.

The tool loads the existing code-local `.env` through `backend/settings.py`.
Credentials are consumed in memory, never included in saved search responses or
exception text. Personal notes, reference images, cached searches, and reports
live under `data_root()/experiments/image-search/`, outside the code checkout.
There is no new data-directory setting. Anki actions are restricted to a read-only
allowlist, with profile checks during sampling; runs against a saved sample need
no Anki connection. No Anki content, media, tags, scheduling, or sync is changed.

| Provider | Configuration | Current reference |
| --- | --- | --- |
| Unsplash | `UNSPLASH_ACCESS_KEY`; secret key is not used | [Documentation](https://unsplash.com/documentation): 50 requests/hour in demo mode; hotlinked previews and attribution |
| Pixabay | `PIXABAY_API_KEY` | [Documentation](https://pixabay.com/api/docs/): 100 requests/minute, 24-hour search caching, no permanent hotlinking or systematic mass downloads |
| Commons (historical only) | No key | [MediaWiki API](https://commons.wikimedia.org/wiki/Commons:API/MediaWiki); individual image licenses apply |
| Openverse (historical only) | Existing optional credentials retained, unused by new runs | [API](https://api.openverse.org/v1/) |
| Pexels | Excluded | [Key issuance notice](https://help.pexels.com/hc/en-us/articles/900004904026-How-do-I-get-an-API-key) |

## Reproduce a run

Activate the project's Python environment. These are deliberate live operations,
not routine tests:

```bash
python -m tools.image_benchmark preflight
python -m tools.image_benchmark sample --notes 10 --seed 20261128
python -m tools.image_benchmark_llama --run-id <printed-run-id> --model llama3.1:8b
python -m tools.image_benchmark run --run-id <printed-run-id> --images 5
python -m tools.image_benchmark run --run-id <printed-run-id> --retry-errors --retry-previews
python -m tools.image_benchmark report --run-id <printed-run-id>
```

`preflight` checks Anki and makes one fresh generic search per active provider.
It is optional; a new run's first real searches also verify credentials without
spending extra generic requests. It never prints keys
or token responses. Normal benchmark searches cache successful/empty results for
24 hours; repeated invocations resume from saved results, including recorded
failures, without repeating completed requests. `--retry-errors` retries only
failed searches once and retains the previous attempts in `results.json`;
`--retry-previews` downloads missing previews using saved URLs without repeating
searches. Successful previews are reused. The official Commons thumbnail hosts
`upload.wikimedia.org` and `thumb.wikimedia.org` are both supported.
Requests have bounded timeouts and conservative per-host pacing. No automatic
retry loop consumes the remaining quota.

The sample reads the selected model's candidate notes, excludes IDs and normalized
English words from all saved prior samples, removes duplicate case-folded,
whitespace-normalized words within the candidate pool, and uses sorted IDs with a
seeded random selection. It records excluded run IDs and the unseen-candidate
count, as well as the active
profile, note model, eligible population, selected IDs, English/Polish text, and
up to three local reference images per note. Missing translations are preserved
as missing rather than fabricated. Reference pictures are not query input.

Before the first `run`, optionally add `queries.json` beside `sample.json`:

```json
{
  "123456789": {
    "query": "kitchen sink",
    "method": "Assistant-prepared from English and Polish; no local LLM"
  }
}
```

Each key must be a sampled note ID. Each entry needs a query of 1–100 characters
and a preparation-method label. This adds a meaning-aware search alongside the
direct English search and reuses the identical query across all four providers.
Queries and image count are frozen once results exist. Local Ollama is not a
runtime dependency for direct searches or rendering saved results.

### Local Llama query preparation

`tools.image_benchmark_llama` contacts only `http://127.0.0.1:11434`, requires an
already installed Llama-family model, and rejects remote-model metadata. It does
not pull models or fall back to a cloud API. The 2026-11-28 run used installed
`llama3.1:8b` with temperature 0, seed 42, context 2048, and a 180-token output cap.
The direct arm remains the stored English expression, not an LLM rewrite.

The other arm sends English and Polish text as JSON to the local model and asks
for one short, concrete English stock-image search phrase, usually 2–7 words,
plus a brief sense rationale. It excludes note images, camera/style instructions,
and manual output corrections. JSON validation checks response completion,
query length, and rationale, not semantic correctness. The exact system prompt,
model digest, generation options, per-note input, raw response, and timing are
saved in `llama-generation.json`; accepted queries and rationales go to
`queries.json`. Interrupted preparation resumes the same configuration without
regenerating completed notes. Preparation is frozen once search results exist.

### Request limits and cache

Five results use one search request with `per_page=5`, rather than five requests.
Ten notes × two strategies therefore need at most 20 searches per provider.
Current documented provider limits are Unsplash demo 50/hour and Pixabay
100/minute; these are not documented daily allowances.

`tools.image_benchmark_quota` adds conservative local rolling budgets: 40 searches
per provider per 24 hours, at most 40 Unsplash searches/hour or 80 Pixabay
searches/minute, and 120 Unsplash export-event attempts per 24 hours. It also
reserves two requests from reported remaining quota, honours provider quota/reset
headers and HTTP 429 cooldowns, and checks planned search capacity before a run.
It counts failed/uncertain requests conservatively. These local daily caps are
workbench policy, not claims about provider account entitlements.

State lives at `experiments/image-search/request-budget.json`, with a process lock
and atomic writes shared by search, PDF export, and the finite export-event
worker. Counters cover requests made since this guard was introduced; provider
headers reflect wider account usage. Credentials and full request URLs are not
stored. Cache hits and offline reports issue no provider requests; if capacity
runs out, the saved benchmark resumes later rather than automatically hammering
the service. CDN image reads are separate from metered search/download-event API
calls.

## Output and interpretation

Each timestamped run has `sample.json`, optional `queries.json`, `results.json`,
`assets/`, and **`report.md`**. The report groups each note, existing image, search
strategy, and provider, displaying the configured number of ranked previews with source,
creator, license, query, status, and search duration. It includes blank manual
top-1-correct/useful-in-top-N evaluation tables. No relevance winner is inferred
from result counts or latency. The `report` command regenerates only Markdown;
keep manual evaluations separately if the report will be regenerated.

Unsplash previews use its original image CDN URLs, including tracking parameters,
with linked photographer credits; internet is needed to view those previews.
Other previews are saved locally where possible. Downloads use allowlisted HTTPS
hosts, refuse redirects, cap files at 10 MiB, and verify image signatures. Failed
previews retain their source link and error rather than being counted as missing
search results. Metadata is escaped before Markdown/HTML rendering.

The original providers differ: Pixabay includes illustrations as well as photos, Commons
searches bitmap files, and Unsplash is photographic. Provider ranking is retained.
Openverse's Wikimedia-source results are marked as potentially overlapping with
Commons; these are not four independent image libraries. The initial 10-note
sample is exploratory, especially for abstract words and ambiguous meanings.

## Typst PDF comparison grid

The optional PDF export uses the local `typst` CLI (verified with 0.15.1) and its
Arial font on this Mac:

```bash
# First export: download the saved Unsplash previews for embedding.
python -m tools.image_benchmark_pdf --run-id <printed-run-id> --download-unsplash
# Later exports reuse all assets and require no network or Anki connection.
python -m tools.image_benchmark_pdf --run-id <printed-run-id>
```

The output is **`report.pdf`** beside `report.md`, with one complete note per A4
landscape page. Each page includes English/Polish text, note ID, existing Anki
reference image, both queries and their preparation method. The grid has one row
per provider. The new two-provider/five-image layout places five direct images
above five local-Llama-query images within each provider's row, making ten ranked
images per provider visible on one note page. Historical four-provider/three-image
runs retain their original six-column layout. A missing result keeps its labelled
empty slot. Images use contain-fit
without cropping and link to the original source; creator and license credits
are included. The PDF embeds every image and works offline, including Unsplash.

`tools/image_benchmark_pdf.typ` owns the layout. Its copied source and JSON input
are saved in the run's `pdf/` directory so the exact document can be recompiled:

```bash
typst compile --root <run-directory> <run-directory>/pdf/report.typ <run-directory>/report.pdf
```

The export does not repeat vocabulary searches. Unsplash export downloads are
explicitly enabled on the first invocation, use only its image CDN, and preserve
the original tracking parameter when recording the documented download event.
A per-photo ledger deduplicates the 60 image slots to 50 actual photo downloads
in the initial run and records successful events before fetching bytes, so an
interrupted download can resume without another event. When the quota reserve is
reached, CDN previews can still be embedded and their download events are queued
in the same ledger. Deliver queued events without searches or PDF rendering:

```bash
python -m tools.image_benchmark_pdf --run-id <printed-run-id> --flush-download-events
# Optional finite worker: sleeps locally at quota boundaries, exits after delivery
# or at most three hours; no persistent scheduler/service is installed.
python -m tools.image_benchmark_pdf --run-id <printed-run-id> --flush-download-events --wait-for-quota
```

The worker obeys the same shared quota guard. The Markdown report stays
hotlinked. Local asset paths are confined to the run directory; text is passed
as JSON data rather than evaluated as Typst markup. Generated PDF files, source,
download ledgers, and all images stay outside the code checkout.

## Verification and execution evidence

Offline regressions cover the Anki write-action boundary, profile changes,
24-hour cache reuse/expiry, secret-redacted transport failures, empty versus
failed searches, download host/redirect restrictions, and resumable escaped
reports. Live preflight succeeded for all four providers on 2026-11-27. The
read-only sample found 376 eligible notes and retrieved 10 reference images.
Ollama was not serving requests, so the first run uses assistant-prepared queries,
explicitly labelled as such. Its `hurricane` note has an empty Polish field and
that query uses English only.

The initial live run completed 80 note/strategy/provider combinations. Commons
returned HTTP 429 for both watering-can searches; an explicit later retry
succeeded, with the original failures retained in attempt history. Final results:

| Provider | Searches with images | Empty searches | Unresolved failures | Returned images |
| --- | ---: | ---: | ---: | ---: |
| Unsplash | 20 | 0 | 0 | 60 |
| Pixabay | 20 | 0 | 0 | 60 |
| Commons | 19 | 1 | 0 | 57 |
| Openverse | 20 | 0 | 0 | 58 |

There are 235 returned image slots: 175 downloaded previews, 60 hotlinked Unsplash
previews, and 10 additional existing-note reference images. No preview downloads
remain failed. These counts measure retrieval, not visual relevance or uniqueness.
All supplied API credentials passed live preflight; Pexels was never called.

The initial benchmark's `python -m tools.check` passed Ruff lint/format (70 Python files), Pyright
with zero errors/warnings, 317 offline tests (311 passed, 6 skipped), and the
frontend TypeScript/Vite build. Seven new regression tests use only mocked HTTP,
fake Anki responses, and temporary stores. The live benchmark is separate from
this guarded verification.

The Typst PDF follow-up passed the full check with 72 Python files, zero Pyright
errors/warnings, 319 offline tests (313 passed, 6 skipped), and the frontend
build. Its two additional regressions cover download-event deduplication across
an interrupted fetch/offline re-export and path traversal/symlink rejection.
The generated PDF was checked with `pdfinfo` and `pdftotext`: exactly 10 A4
landscape pages, exactly one distinct sampled note per page, and all four source
rows plus both query-strategy column groups on every page. Rendered pages were
visually inspected, including the longer two-word heading after the final font
adjustment. All 235 result-image slots and 10 reference images are embedded.

### Two-provider local-Llama run — 2026-11-28

Run `20261128T094307Z` sampled 10 different words from 366 unseen candidates,
excluding the first run's 10 notes/words. All 40 search combinations returned five
images: 100 Unsplash slots and 100 Pixabay slots, with zero authentication,
search-rate-limit, or preview-download failures. Each provider received 20 search
requests; Unsplash then reported 30/50 remaining hourly quota.

The local Llama outputs are retained verbatim, including a semantic mistake:
`chin` + Polish specifying the body part produced `man's facial hair`. This is
experimental evidence, not an accepted query to apply to the collection.

The PDF embeds all 200 result slots plus the 10 original reference images; its
100 Unsplash slots reuse 95 unique photos. Recording export events consumed 28
additional metered calls before the guard preserved the final two requests.
The remaining 67 events were queued for a finite quota-aware worker; this does
not prevent offline PDF review. Its log is under the data-root `logs/` directory.

The full check passed with 75 Python files, zero Pyright errors/warnings, 325
offline tests (319 passed, 6 skipped), and the frontend build. Follow-up regressions
cover unseen-word sampling, local-model provenance/resume, persistent request
reserves and cooldowns/daily budgets, five-result PDF rank preservation and legacy
provider inference, and deferred export-event delivery. PDF text verification
confirmed 10 distinct new notes with no overlap, one per page, and both search
strategies for both active providers on every page. Rendered pages were inspected.
