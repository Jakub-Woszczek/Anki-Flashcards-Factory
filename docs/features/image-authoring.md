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
and `image`. The model now has two review directions (see the migration below).
Since 2026-11-29, its destination follows the effective note type's source/global
[routing rule](anki-target-routing.md); an explicit one-card deck override wins.
Removing the image restores the ordinary effective type and its route. Existing-note
image selection/enrichment in the app remains deferred. When refreshing an existing image-model
note, its current `image` field is shown in the full current/proposed field comparison
and retained unless a separately supported update changes that field.
The `IMAGE` candidate tag is not a requirement or an automatic migration signal.

### Diki pictures first

After a Polish selection is saved to the draft, the UI asks the backend to
prepare directly advertised pictures from the Diki entry bundles that contain
at least one of those translations. Pictures stay in Diki's order; a translation
shared by multiple bundles qualifies each of them. Preparation runs in an
independent two-worker queue and shows per-candidate loading/error status.
Translation processing and saving without an image remain available.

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
When the choice of translations changes, the picker refreshes the eligible
pictures. Preview and saving recheck a selected Diki image against the current
draft; replace or remove a picture that no longer matches. An older resumed draft
rebuilds the image bundles from its Diki lookup before showing the picker.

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

All image selection/discovery state is server-owned. The client sends a candidate ID,
not an arbitrary URL, path, image HTML, or file. Every action validates the
current source-entry ID and resolved headword before and after slow work.
Assisted-query IDs also bind the selected meanings. Stale autosaves cannot forge,
clear, or replace an image selection; selection/clearing has a dedicated endpoint.
Image actions are available for new notes only.

Selecting/preparing a picture stores it locally, not in Anki. At **Create and
continue**, the normal save journal imports one image via `storeMediaFile`, uses
Anki's actual returned filename, and writes one centered image into the `image`
field using the [trial gallery layout](../decisions/0013-trial-picture-layout.md).
Diki images have no visible credit footer; their source information remains in
cache metadata and the picker. External-provider images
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

## Existing-note migration — 2026-12-12

The first batch added pictures to 190 existing notes that lacked a picture
and had exactly one verified cached Diki image in the entry bundles matching their
saved Polish translations. This pass required each translation to identify a unique
bundle; the follow-up below removed that restriction.
Pictures from other senses of the same headword did not qualify.

- Converted 181 `Basic [reverse+audio]` notes to `Basic [reverse+audio+image]`
  and moved both cards per note (362 cards) to `English::6#-wiht-picture`.
  The owner had added a second picture-model template in Anki. Native conversion
  mapped English → Polish to `Card 2` and Polish → English to `Karta 1`.
- Added images to 9 `Basic [reverse+audio+verb_forms]` notes. Their 18 cards
  already belonged to `English::9#-verb-forms`.

The migration reused the app's cache media and HTML builders and verified all
190 images through AnkiConnect. Rehearsal and live read-back confirmed both review
directions rendered, the 380 card IDs and scheduling stayed intact, and all 2,711
review entries for those cards were preserved. Other fields, tags and unrelated
notes/cards were unchanged. Backup and receipt:
`~/Library/Application Support/Anki migration backups/picture-backfill-20261212T061507Z/`.

### Multiple matching images

A second batch added all 58 matching cached Diki pictures to 25 notes: 19 with
two pictures, four with three, and two with four. The pictures follow Diki's order
in the [trial gallery layout](../decisions/0013-trial-picture-layout.md): pairs sit
side by side, with any unpaired last picture centered.

Native conversion moved 48 existing cards from 24 ordinary notes to
`English::6#-wiht-picture`. The two cards of the one verb-form note stayed in
`English::9#-verb-forms`. Rehearsal and live verification confirmed the images
rendered in both directions and preserved all 50 card IDs, scheduling, and 386
review entries. The first batch and the three notes flagged for repeated
translations were untouched in this batch.
Backup and receipt:
`~/Library/Application Support/Anki migration backups/picture-gallery-backfill-20261212T062731Z/`.

### Translations repeated across Diki entries

The owner clarified that an entry bundle qualifies if it contains any saved
Polish translation, even when the translation also appears in another bundle.
Rechecking `hoist`, `erase`, and `catwalk` with this rule found one cached image
per note. All three notes were converted and their six original cards moved to
`English::6#-wiht-picture`. Rehearsal and live verification confirmed the images
rendered in both directions and preserved card IDs, scheduling, and 40 review
entries. Backup and receipt:
`~/Library/Application Support/Anki migration backups/picture-meaning-backfill-20261212T063620Z/`.
