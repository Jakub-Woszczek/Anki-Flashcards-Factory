# Optional images during new-word processing

Implemented 2026-11-28 on `experiment/image-search-benchmark`, following the
owner's research review and explicit implementation approval.

## Workflow and confirmed scope

Image selection belongs to normal creation of a newly resolved Diki word. The
owner can select **one image** or none; opening the picker never commits a note
or requires an image. A chosen image is part of the persisted draft and backend
preview. **Remove image**, **Use no image**, and closing the dialog are supported;
closing retains the current choice, including no choice. The existing
**Create and continue** action saves the complete note.

A selected image changes only this new note's effective type to the existing
`Basic [reverse+audio+image]`, with fields `en_word`, `pl_translation`, `audio_en`,
and `image`. Its existing image + Polish → English + audio template is used.
Since 2026-11-29, its destination follows the effective note type's source/global
[routing rule](anki-target-routing.md); an explicit one-card deck override wins.
Removing the image restores the ordinary effective type and its route. Existing-note
image selection/enrichment remains deferred. When refreshing an existing image-model
note, its current `image` field is shown in the full current/proposed field comparison
and retained unless a separately supported update changes that field.
The `IMAGE` candidate tag is not a requirement or an automatic migration signal.

### Diki pictures first

On word load the UI automatically asks the backend to prepare directly advertised
vocabulary pictures from the selected English entry. Their preparation runs in
an independent two-worker queue and shows per-candidate loading/error status;
translation processing and saving without an image remain available.

`external_apis/diki_images.py` reads only direct
`:scope > a.dictpict > img.pict` elements in entries already resolved by
`select_entries`. It accepts advertised HTTPS `www.diki.pl/images-common/words/`
JPEG paths and deduplicates them in dictionary order. It excludes phonetics,
decorations, other entries, CDN thumbnails, and picture-detail pages. Relative
URLs are resolved to Diki's origin, not guessed from the word. These JPEGs require
separate downloads; cached HTML contains their URLs rather than image bytes.

Diki image reads reuse the existing transport's request lock, offline mode,
timeouts, size limits, pacing, and anti-bot cooldowns through `fetch_image`.
Valid JPEG bytes are not scanned as if they were challenge-page text. Candidate
failures are independent of a successful dictionary lookup. Explicit **Retry Diki
pictures** retries failed candidates; ordinary polling does not loop on failures.

Picture-detail pages, additional thumbnail sources, and Polish meaning-ID labels
are pending exploration in [the owner's todo list](../todo.md), not part of this
parser's accepted behavior.

### Remote preparation — 2026-12-01

Automatic remote preparation now includes these same direct Diki pictures for
both source tiers: first-100 buffers, then remaining vocabulary below existing-note
HTML coverage. Plans come from retained selected-entry HTML and carry its digest;
the worker downloads only the bounded advertised JPEG URL. Images are independent
of HTML/audio work and share the worker's request/runtime/storage limits.

The Mac validates provenance and JPEG bytes, normalizes into the same local
candidate/asset cache, commits/fsyncs files and index, and reads back before ACK.
Opening the picker offline then reuses those assets without a Diki request.
Preparation does not choose an image. Confirmed missing pictures have durable
HTML-bound receipts; transfer failures and lost ACKs resume through the existing
journals. The import-only cache handle does not run provider usage delivery.
Newly imported HTML can produce picture goals for a subsequent launch's finite
drain. See [full-source preparation](remote-downloads.md#full-source-preparation--2026-12-01)
for rollout and verification.

### External picker

**Add image / Search images** opens an in-app dialog and performs direct text
searches against **Unsplash and Pixabay only**, requesting five results per
provider. There are no external search or Llama requests on ordinary word load.

**Try a Llama-assisted query** explicitly invokes installed local Ollama
`llama3.1:8b`, using the English headword and currently selected Polish meanings
(excluding formatting break markers). It displays the generated query and adds
five results per provider, retaining the original ten: up to 20 external
candidates plus the Diki candidates. The prompt asks for a short headword-anchored
search phrase; output validation requires the whole headword. It rejects cloud
model metadata, incomplete/invalid JSON, and phrases that lose the headword.
Inference is loopback-only with inherited HTTP proxies disabled, with no model
pull or cloud fallback. If local inference fails, direct search remains usable.

Searches are independent per provider; a failure or quota reserve at one source
does not hide the other's results. Retry buttons preserve successful/cacheable
results. Creator/source links are shown beside candidates. The dialog supports
Escape, focus trapping, a persistent close header, and smaller-screen layouts.

## Image storage and Anki behavior

The backend decodes the selected image with Pillow, applies EXIF orientation,
fits it inside **800 × 800 pixels** without cropping or upscaling, and removes
source metadata. Ordinary photographs become JPEG at quality 82; transparency is
preserved as PNG. Input is bounded to 10 MiB and 24 megapixels. Unsupported or
invalid image bodies cannot become selected assets. Unsplash downloads request
an 800-pixel bounding box; Pixabay uses its standard web-size image.

Normalized assets are content-addressed, with durable candidate/source metadata.
The same prepared photograph appearing in multiple query groups can reuse its
bytes. Missing/corrupt assets fail integrity checks; explicit preparation can
repair their cached bytes. Source links are constrained to the known provider
sites, downloads use allowlisted HTTPS hosts, and redirects are refused.

All selection/discovery state is server-owned. The client sends a candidate ID,
not an arbitrary URL, path, image HTML, or file. Every action validates the
current source-entry ID and resolved headword before and after slow work.
Assisted-query IDs also bind the selected meanings. Stale autosaves cannot forge,
clear, or replace an image selection; selection/clearing has a dedicated endpoint.
Image actions are available for new notes only.

Selecting/preparing a picture stores it locally, not in Anki. At **Create and
continue**, the normal save journal imports one image via `storeMediaFile`, uses
Anki's actual returned filename, and writes one `<img>` into the `image` field.
Diki images use only that image tag, with no visible credit footer; their source
information remains in cache metadata and the picker. External-provider images
also include escaped creator/source credits. The existing single pronunciation-audio path is
retained. The note read-back now also retrieves the selected image and verifies
its exact SHA-256 digest, with a bounded base64 decode.

A failed pre-creation image upload retains the word and permits retry or removal
of the image. A journal marker distinguishes image preparation from an uncertain
`addNote` submission, so retry cannot confuse those stages. The existing
acknowledged-creation rule still applies: a positive note ID followed by an
unavailable image-confirmation request produces an explicit warning; an actually
mismatching image remains a verification failure. Queue-removal recovery remains
separate from note/media submission.

## Persistence and requests

`backend/settings.py` owns the new `image_cache_directory()` helper. Runtime data
lives under required `ANKI_FACTORY_DATA_DIR`:

```text
image_cache/
  index.sqlite3       # candidates, normalized asset metadata, assisted queries, usage events
  assets/             # content-hashed JPG/PNG files
  search/             # successful/empty provider results cached for 24 hours
  locks/              # cooperating preparation/search locks
```

Source API credentials are read server-side from the existing `.env`; they never
appear in the frontend or saved response metadata. `image_quota_directory()`
intentionally points to the existing experiment's `experiments/image-search/`
ledger so the app, benchmark, and queued export events share the account budget.
`external_apis/image_quota.py` owns that guard; the old tools import remains a
compatibility wrapper. Concurrent response headers cannot refund another request's
reservation. The first implementation keeps the conservative experiment budgets
and two-request remaining-quota reserve described in the
[benchmark documentation](image-search-benchmark.md#request-limits-and-cache).

Each direct round costs at most one search per provider, not five. Llama is local;
its additional search round likewise costs at most two provider calls. Successful
and empty searches are cached for 24 hours. Fresh five-result benchmark snapshots
can also satisfy the equivalent application search without another API request.

Only an accepted Anki image-note save schedules Unsplash's download event. The
durable event is deduplicated by save ID and delivered in the background under
the same quota guard, with pending events retained for later retry. Discarding or
clearing a draft creates no usage event. Image-cache workers and provider sessions
are closed during application shutdown.

If a verified note's usage event cannot be queued because local storage failed,
the save reports a specific warning rather than claiming the note is unsaved or
submitting it again. Encoded image/audio bytes are omitted from Anki media-error
diagnostics.

## Main code locations

- `external_apis/diki_images.py`, `diki_api.py`, `diki_resources.py`: discovery and
  Diki transport.
- `external_apis/image_sources.py`, `image_llama.py`, `image_quota.py`: provider
  search, local query assistance, and account-wide budgets.
- `external_apis/image_resources.py`: candidate/asset persistence, preparation,
  resizing, cache integrity, credits, and deferred usage events.
- `backend/image_workflow.py`, `schemas.py`, `app.py`: entry-bound actions and
  verified local image responses.
- `backend/services.py`, `word_completion.py`: per-note target, preview, media
  import, read-back, and recovery.
- `frontend/src/ImagePicker.tsx`, `ImagePicker.css`, `App.tsx`, `types.ts`: optional
  picker panel/dialog, current selection, and integration with ordinary saving.

## Verification

Offline tests use a reduced, controlled gallery fixture derived from retained
trunk/roundabout HTML, generated bitmap bytes, fake provider responses, and fake
Anki collections. Coverage includes entry scoping and URL restrictions, offline
Diki image reads, background preparation/cache reuse, EXIF/alpha/800-pixel bounds,
headword-preserving local queries, malformed bodies, credential-redacted failures,
24-hour provider cache reuse, stale source entries, server-owned draft state,
optional selection/clearing, Anki-returned filenames, retry before `addNote`,
exact stored-image verification, and acknowledged creation when media confirmation
is unavailable.

An isolated headless-Chrome smoke check intercepted every backend request and
blocked external traffic. It exercised automatic Diki candidates, zero automatic
provider/Llama calls, ten direct plus ten assisted results, closing without
selection, draft-only selection, clearing/restoring the normal target, partial
provider-quota errors, and creating a normal note after choosing no image. It
reported no uncaught browser errors. The existing collection and real provider quotas
were not used by this verification.

Final verification: `python -m tools.check` passed Ruff lint/format (83 Python
files), Pyright with zero errors/warnings, **349 guarded offline tests** (343
passed, 6 skipped), and the frontend TypeScript/Vite build. The isolated browser
smoke check also passed against the built frontend.
