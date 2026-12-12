# Remote Diki downloader

Last updated: 2026-12-10. The existing-note picture backfill uses the worker's
existing image-plan and backlog support.

The owner requested restoring the Northflank downloader from stash
`8d5a6b5570d15ae80eb73ea66650c7ab51c0b13e` (index parent `12bc1d6`) while
preserving its behavior. The worker is an optional remote dictionary-preparation
component; the browser, backend, queues, and Anki remain on the Mac.

## Preserved workflow

As of 2026-11-29, the updated worker additionally advertises `verbFormsVersion: 1`
and accepts independent audio-only verb-form plans bound to retained Mac HTML.
These share existing budgets, transfer/ACK recovery, and cleanup. Update the worker
to enable form downloads; an older worker does not prevent ordinary HTML coverage.
See [verb-form preparation](verb-forms.md#independent-recordings-and-remote-preparation).

1. The Mac explicitly submits missing work from text lists or command-line words.
   It neither consumes nor rewrites the source queues.
2. A single resident worker fetches directly from Diki into a durable `/data`
   volume, including SQLite jobs, budgets, retries, and transfer records.
3. Completed work stays remote until the Mac requests it. Manual `pull` remains
   available; the application's automatic startup flow is described below.
4. Pull stages and validates the complete manifest and payloads, imports into the
   shared local cache, then re-reads the imported data before sending an ACK.
5. The server commits delivery before deleting payloads. Stable manifests, local
   journals, and delivery tombstones support interrupted transfers and lost ACKs.

The Mac never uploads cached HTML. If only audio is missing it submits bounded
advertised recording URLs, the local HTML digest, and selector version. Missing
recording links are recorded locally; exhausted remote URLs produce a small
no-audio receipt. Audio-only transfers require the original local HTML.

Default budgets are 800 upstream attempts and 3,600 active work seconds per
UTC day, 180-second slices, 10 words/cycle, 128 MiB pending payloads, 60-second idle
polling, and five failed attempts before explicit retry. Requests use the existing
20±5-second pacing and adaptive cooldowns. Manual retry/redownload flags preserve
global budgets/cooldowns and guard old ACKs against new job generations.

## Integration with the current checkout

- Imports use `external_apis` and `diki_api.py`.
- Mac commands load `backend.settings.load_environment`; local resources and list
  overrides follow the single `ANKI_FACTORY_DATA_DIR` contract.
- Validation uses the current shared result inspector and resolved-headword rules.
  Case-distinct jobs/resources remain separate. Old alias metadata is reinterpreted
  locally rather than forcing a new HTML fetch.
- Imports can seed missing local canonical-headword cache keys while preserving
  source provenance. These alias copies are not necessarily HTML fetched by the
  canonical link; local lookup verifies provenance and fetches canonical HTML when
  needed. Server-side alias seeding is disabled because remote payloads are
  temporary, job-owned outbox data; ACK cleanup must not leave unrequested
  canonical copies behind.
- Ordinary transfers remain version 2; image-containing batches use version 3;
  legacy protocol-1/2 manifests remain readable. The
  current audio discovery version is 2; client/server selector versions must match
  for audio plans and negative results, as required by the original protocol.
- Shared cache writes fsync files and directories and commit SQLite with
  `synchronous=EXTRA`/`fullfsync=ON` before an import can be acknowledged.
- Bearer secrets stay in runtime configuration, HTTPS certificates are verified,
  redirects are refused, source URLs are allow-listed, and artifacts use SHA-256.
  No credential or certificate is embedded in the image.

## Worker image import coverage — 2026-11-30

The owner reported a Northflank startup failure importing
`external_apis.diki_images`. The image's explicit module list predated image and
verb-form support: both `diki_images.py` and `diki_verb_forms.py` were omitted even
though the shared parser now imports them. Both modules are now copied into the
worker image. The Dockerfile also imports `deploy.northflank.app` after all source
copies, so an incomplete packaged import graph fails the build before deployment.
This import does not start the worker, require runtime secrets, or open `/data`.
The image retains its explicit source allow-list and excludes personal data.

Verification: `python -m tools.check` passed Ruff lint/format (90 Python files),
Pyright with zero errors/warnings, 401 tests (395 passed, 6 skipped), and the
frontend TypeScript/build. The Linux/amd64 `diki-remote:packaging-fix` image built
successfully, including the import check. Its default entrypoint passed a local
smoke test with a 256 MiB limit, temporary `/data` tmpfs, disposable runtime token,
and external networking disabled: health reported protocol 2, unauthenticated
status returned 401, authenticated status advertised scheduling/verb-form support
with an empty queue and zero upstream requests, and graceful shutdown exited 0.
The disposable container was removed. Northflank needs a rebuilt image deployed
from the corrected revision; this local verification did not change the service.

## Ready HTML categories — 2026-11-25

Remote status keeps the existing numeric `jobs.ready` and adds `readyHtml` with a
`total` and `categories` count map, plus a separate `readyAudioOnly` count. HTML
categories use the same `external_apis.diki_page.inspect_page` primary result as
the application's [existing-note statistics](offline-cache.md#strict-coverage-for-existing-anki-notes):
`entries`, `suggestions`, `related`, `collocation`, `not_found`, and `unknown`.
Zero-count categories remain visible. Backfill also reports `missing` for absent
HTML and `unusable` for unreadable or integrity-mismatched HTML; neither is silently
counted as an entry. Unprocessable Anki fields do not reach the node's word queue.

These are ready-job counts, not Anki-note counts or a cumulative download history.
`readyHtml.total` includes every ready HTML job, including missing/unusable ones;
its categories sum to that total. Since picture preparation was added on 2026-12-01,
`readyHtml.total + readyAudioOnly + readyImageOnly` equals the number of ready jobs.
Audio/image-only jobs, including negative receipts without a payload, do not
contribute to HTML counts even if reusable HTML remains on disk.
Jobs stay ready while their manifest is in flight and leave these counts on ACK,
or when an unbatched job is promoted into a queued generation.

New ready jobs persist their HTML category and validated artifact digest together.
On worker initialization, an additive migration backfills pre-upgrade ready jobs
from retained files, checking both cache integrity and the frozen artifact digest.
Missing/unusable backfill results are reconsidered on a later restart. Status
requests aggregate saved classifications in one SQLite snapshot; they do not read
or reparse HTML, contact Diki, repair files, or change transfer state. This is a
classification snapshot, not a continuous disk-integrity audit. The existing
validator still rejects unknown downloaded layouts before they become ready.

The worker must be redeployed to expose these additive status fields. Existing
queues, budgets, stable manifests, transfer protocol, and client commands are
preserved. The existing `python -m tools.diki_remote status` command prints the new
fields directly; older clients can continue using the original numeric job counts.

Verification uses temporary data and fake HTTP: six offline regressions cover
app/node category agreement, zero counts, migration without refetch or manifest
changes, persisted classifications across restart, cheap read-only status, missing/
corrupt/changed HTML, audio-only negative receipts, and generation/ACK transitions.
The full project check passed Ruff lint/format (68 Python files), Pyright with zero
errors/warnings, 310 tests (304 passed, 6 skipped), and the frontend TypeScript/build.

## Daily request limit — 2026-11-24

Historical change; the current default is **800**, increased on 2026-12-01 as
documented below. Existing explicit runtime configuration must be updated too.

At the owner's request, the worker's daily Diki HTTP-attempt default increased
from 100 to **400** in both configuration paths and the deployment environment
example. All attempts, including failures and 404s, count toward this limit.
The separate 3,600-second active-work budget includes pacing waits and can stop
work before 400 attempts are used. Priorities, pacing, cooldowns, and the UTC reset
retain their existing rules.

Existing deployments must set `REMOTE_REQUESTS_PER_DAY=400` if they explicitly
configured the old value, then redeploy and verify `requestLimit: 400` through
remote status. A code push alone does not override a deployed environment value.
See [deployment budgets](../../deploy/northflank/README.md#budgets-and-pacing).

## Automatic scheduling — 2026-11-23

[ADR 0009](../decisions/0009-remote-preparation-scheduling.md) owns the accepted
behavior. With `DIKI_REMOTE_URL` and `DIKI_REMOTE_TOKEN` configured, FastAPI lifespan
starts one application-scoped coordinator. Importing modules or opening another
workspace does not start it again. Missing configuration leaves local behavior
unchanged; partial configuration/unsupported workers are visible in the offline
panel without blocking vocabulary processing.

### Recurring buffers and existing-note coverage

- Select the first **100 nonempty occurrences per source file before deduplication**.
  Shared words download once and meaningful case remains separate. Invalid or
  duplicate occurrences count toward the window; failures do not expand it.
- Since 2026-12-01, submit the remaining source vocabulary too, below existing-note
  HTML coverage. Both source tiers also prepare direct pictures and form audio;
  the 100-entry window is only a priority boundary. See the current behavior below.
- Submit missing HTML/audio goals in background at startup and after successful
  source removal. Save/update, discard, custom-card completion, and removal retry
  are covered. Failed removal and review-only saves do not advance source windows.
  Notifications coalesce; no HTTP request runs inside source/save locks.
- Explicit `export-coverage` reads normal Anki note types once and saves
  `diki_cache/coverage/inventory.json`. Missing-Diki and image-only types are excluded.
  Invalid/unprocessable English fields are reported; notes are not changed. An
  already prepared word list can be loaded with `coverage --file`. Since
  2026-11-24, the separate [existing-note coverage worker](offline-cache.md#strict-coverage-for-existing-anki-notes)
  also reconciles this export with Anki once per launch, after publishing saved
  statistics. Version 2 retains note IDs/fields/errors alongside the word list.
- The remote scheduler reads that saved file and submits **only missing HTML** at
  coverage priority, reusing partial cache coverage and safe capitalization aliases.
  The [picture backfill](#existing-note-picture-backfill--2026-12-10) runs separately.
  Successful inventory reconciliation notifies it to reconsider the refreshed word list. The
  inventory is outside `words_to_add/` and cannot become a consuming source queue.
- Eligible buffer jobs precede eligible coverage jobs, which precede remaining-source
  jobs, FIFO within each class.
  Existing manual jobs default to buffer priority. Running requests, retry delays,
  global cooldowns, daily budgets, storage limits, and failure ceilings remain.
- HTML-only goals can gain audio without another HTML fetch. Frozen manifests
  remain unchanged; follow-up generations preserve old-ACK isolation. Terminal
  failed jobs still require explicit retry.
- Server-origin-scoped accepted-goal receipts in the local cache index avoid
  repeated submissions. They do not replace source files or count remote work as
  locally cached. Existing server receipts still protect against accidental replay
  after volume loss or cache deletion; use the documented explicit recovery flow.

### One startup drain, immediate import

A separate drain worker recovers interrupted journals, snapshots ready job
generations once, then downloads, validates, **immediately imports and ACKs** each
batch before requesting the next. It handles multiple 10-word batches; jobs that
complete after the snapshot wait until another launch. There is no periodic remote
polling during the session. A separate submission worker keeps replenishment
independent of slow downloads.

Automatic imports retain valid independent local snapshots, use short cache locks,
validate audio against retained HTML, and journal reconciliation before ACK.
Incomplete batches never reach cache; interrupted downloads/imports/lost ACKs
recover through durable journals. Changed audio-only source HTML still blocks ACK.

Shutdown signals cancellation without joining network waits, importing an exit
backlog, or intentionally deferring ACKs. The existing Anki sync flow is independent.
The offline panel now emphasizes strict existing-note HTML coverage and its
manual-review list. The routine submission/drain summary was removed at the
owner's request on 2026-11-24; actual errors remain visible. Refreshing it does not
contact Northflank.

Scheduling needs a worker reporting `schedulingVersion: 1`. Additive migrations
preserve jobs, manifests, receipts, and budgets. Protocol-2 artifacts and existing
manual APIs stay supported. Publishing/redeploying code remains an owner operation.

After updating the worker:

```bash
# Optional explicit read-only Anki export. Startup can also create/reconcile it.
# No dictionary fetch or note changes from the export itself.
.ankiFac/bin/python -m tools.diki_remote export-coverage
# Normal launches then reconcile, submit, and drain automatically.
.ankiFac/bin/python main.py --app
```

Bare manual `submit` retains full-list behavior at buffer priority. Automatic
preparation applies the three tiers. Manual `coverage` submits inventory HTML only; manual `pull` retains its
immediate import/ACK behavior.

## Full-source preparation — 2026-12-01

Implemented following the owner's request to continue downloading complete source
files after the useful buffer and existing-note coverage goals. [ADR 0009](../decisions/0009-remote-preparation-scheduling.md)
owns the detailed scheduling and transfer rules.

| Priority | Input | Resources |
| --- | --- | --- |
| `buffer` (0) | First 100 nonempty occurrences of each file, before deduplication | HTML, main pronunciation, available form recordings, direct Diki pictures |
| `coverage` (1) | Saved existing-Anki vocabulary inventory | Missing HTML only |
| `source_backlog` (2) | All remaining source vocabulary | Same resources as buffers |
| `source_backlog` (2) | Existing Anki notes without a picture | Direct Diki pictures from retained HTML |

Discovery reads each file once; shared words/resources download once, meaningful
case remains separate, and source advancement promotes already queued work.
HTML-only coverage retains its own priority when source audio is added: the lower
priority enrichment can follow its frozen HTML generation after ACK. Invalid
source entries and unreadable files remain visible without excluding readable
sources. Submissions use the existing bounded batches and origin-scoped durable
accepted-goal receipts. Files and Anki notes are not changed by preparation.

Form jobs now inherit their source tier instead of always using buffer priority.
Pictures use independent `@diki-image:<sha256>` URL-addressed jobs, with a plan
binding query, HTML digest, selected-entry direct JPEG URL, and discovery version.
No cached HTML is uploaded, no URLs are guessed, and external-provider searches
are still explicit. Image requests use the shared daily/runtime/storage budgets,
pacing, cooldowns, and failure ceiling. A 404 produces a small missing-picture
receipt, not a retry loop; changed HTML/version can reconsider the negative result.
Although Diki advertises `.jpg` URLs, its image bodies may be PNG. The worker and
Mac accept actual JPEG/PNG content types independent of URL suffix, while rejecting
other formats, undecodable content, and images above 24 megapixels with distinct
failure messages. The existing image cache normalizes accepted images for use.
To explicitly requeue failed image goals after a worker update, use
`.ankiFac/bin/python -m tools.diki_remote images --retry-failed WORD...`; this
re-discovers only direct Diki pictures in retained HTML for the supplied words.
For example, `images --retry-failed go trunk cosy "rolling pin" brush
"whipped cream" route` retries the seven currently reported failed pictures. It
does not alter vocabulary queues or retry unrelated failed jobs.

Mac import checks the original retained HTML before picture download, validates
checksums and JPEG/PNG bodies, normalizes into the existing `image_cache` (800-pixel bound),
commits files/index durably, and reads back the asset/receipt before ACK. Pictures
then appear in the ordinary offline picker without a Diki request or automatic
selection. Failed image jobs are independent of HTML/main audio. Journals retain
original bytes through interrupted imports and lost ACKs; issued manifests stay
immutable, and repeated old ACKs cannot delete newer image generations.
Bearer credentials remain runtime-only, HTTPS certificates are verified, redirects
are refused, and plans/artifacts use SHA-256 and the existing Diki URL allowlist.

The coordinator discovers form/picture plans from already cached HTML, including
after the one startup drain. Results completed after that snapshot arrive on a
later launch; there is still no periodic pull or exit-time import.

Update both Mac and worker. Status adds `sourceBacklogVersion: 1`,
`imagePlansVersion: 1`, and `readyImageOnly` (including missing-picture receipts).
`readyHtml.total + readyAudioOnly + readyImageOnly` equals `jobs.ready`.
Image-containing manifests use protocol 3; ordinary batches and the base status
protocol remain 2. Old protocol-1/2 manifests remain recoverable. An older worker
reports unsupported preparation clearly while ordinary buffers/coverage continue.

The daily HTTP-attempt default is now **800** in both configuration paths and the
deployment example. The separate active-runtime default remains **3,600 seconds**;
it includes pacing and can stop work before 800 attempts. Existing Northflank
deployments must change an explicit `REMOTE_REQUESTS_PER_DAY=400` to `800`, redeploy,
and verify `requestLimit: 800` through status.

Verification: `python -m tools.check` passed Ruff lint/format (91 Python files),
Pyright with zero errors/warnings, **421 tests (415 passed, 6 skipped)**, and the
frontend TypeScript/production build. Twenty added offline regressions plus updated
window assertions cover tier ordering/promotion, shared HTML/enrichment priorities,
form priorities, image provenance/URL validation, cache reuse, normalized offline
picker assets, budget/rate-limit behavior, missing receipts, corruption, failed
commits, interrupted transfers/lost ACKs, old-ACK isolation, and older workers.

The Linux/amd64 `diki-remote:full-source-preparation` image built successfully with
its packaged import check and Pillow. Its default entrypoint passed a smoke test
under 256 MiB with temporary `/data`, a disposable token, and external networking
disabled. Health/authentication, new capabilities, 800 requests/3,600 seconds,
packaged JPEG decoding, zero upstream work, and graceful exit 0 were verified;
the disposable container was removed. The live worker was not changed.

### Scheduling verification

The separate header health button is documented below; its checks do not run a
scheduler reconciliation or a startup drain.

`.ankiFac/bin/python -m tools.check` passed Ruff lint/format (61 Python files),
Pyright with zero errors/warnings, 276 tests (270 passed, 6 skipped), and frontend
TypeScript/build. Twenty-five new regressions exercise exact occurrence windows,
inventory scope/partial reuse, queued/running/frozen/delivered promotions, old-ACK
isolation, multi-batch finite drains, cancellation/lost-ACK recovery, retained cache
snapshots, real app lifespan/source hooks, immediate import, nonblocking shutdown,
and unreadable-book isolation. Old manual transfer/migration tests also pass.

The local `diki-remote:scheduling` Linux/amd64 image built and passed a default-
entrypoint smoke test under a 256 MiB limit. Authenticated status exposed
`schedulingVersion: 1`; an empty finite snapshot/drain worked with zero upstream
requests and external networking disabled. All implementation tests used temporary
data and fake integrations; no personal inventory was exported and the live worker
was not changed.

## Existing-note picture backfill — 2026-12-10

The read-only startup Anki inventory records words with at least one in-scope
note without an `<img src>` in its stored fields. Previously saved inventories
still drive HTML coverage; a successful Anki reconciliation (or
`tools.diki_remote export-coverage`) supplies the picture eligibility list.
One note's existing image does not exclude another image-free note for the same
word. A note type that supports pictures can still qualify if its fields lack one.

The coordinator reads verified cached Diki HTML and queues direct JPEG links from
the resolved entry at backlog priority. Words in the source queues use their
existing source priority. Jobs are deduplicated by URL and reuse prepared assets,
missing-picture receipts, and accepted remote goals. The worker downloads the
JPEGs; the Mac validates and imports the results into `image_cache` before ACK.
Anki fields, cards, and queues are not changed. Choosing and attaching a picture
for an existing note's meaning is a separate workflow.

When reporting picture backfill progress, an eligible image link with a confirmed
404 and a missing-picture receipt matching the retained HTML counts as an
**invalid image**. Report it separately and exclude it from the count of images
still needing download. Evaluate each link independently: another valid link in
the same HTML still counts, and transient failures remain outstanding.

Restart the updated Mac app with Anki running to refresh the inventory and submit
the backfill. A worker already reporting `imagePlansVersion: 1` and
`sourceBacklogVersion: 1` needs no redeployment for this change. As with other
resources, pictures that finish after the startup drain are picked up on a later
launch or by `.ankiFac/bin/python -m tools.diki_remote pull`.

## Node connection indicator

The homepage header has a clickable Node status pill beside Anki and Gemini.
It checks once when that header mounts and again on click; there is no interval
polling. Checking is independent of the existing home/Anki status request, so a
slow or unavailable node does not hold up the rest of the page.

The browser calls `/backend/remote-node/health`. The local backend uses the
configured URL/token for an authenticated, read-only `GET /v1/status`, with short
2-second connect/3-second read timeouts, certificate verification, redirects
disabled, and the existing bounded JSON reader. Credentials and remote response
contents are not forwarded to the browser.

Green means the authenticated node API responds with a supported status shape;
red means it is unavailable or the check failed. Checking/not-configured states
use a neutral indicator. If the local backend cannot answer, the label is Unknown
rather than claiming the remote node is down. Hover/focus details provide the
result and last-check time. A reachable older worker can be online while still
requiring an update for automatic scheduling; the details explain this.

API health is separate from Diki reachability, cooldown, and queue progress. The
check submits no jobs, fetches no dictionary content, and triggers no transfer.

Verification: the full project check passed with 63 formatted Python files, zero
Pyright errors/warnings, 283 tests (277 passed, 6 skipped), and frontend production
build. Seven new offline regressions cover bounded/authenticated read-only status,
missing configuration, authentication failure without secret exposure, timeouts,
malformed status, older-worker/cooldown distinction, and the separate local route.
All HTTP was fake; no live node, Diki, or Anki request was used for these checks.

## Deployment and verification

The [deployment guide](../../deploy/northflank/README.md) owns configuration,
commands, persistent-volume requirements, limits, and recovery procedures.
Northflank account entitlement, cost, deployment, and live Diki connectivity must
be recorded separately from local implementation checks.

The restored regression suite covers staging, corruption, authentication, budgets,
storage pressure, durable cleanup, lost ACKs, explicit retries, real subprocess
SIGKILL recovery, and HTML-free audio instructions. Port regressions cover aliases,
case-distinct recordings, current non-entry page types, and old alias metadata.
Standard checks use fake integrations and temporary data. Four real loopback HTTP
streaming tests run only with explicit `RUN_LOOPBACK_TESTS=1`; the guarded offline
runner disables them even if that variable was inherited.

Verification on 2026-11-22: `.ankiFac/bin/python -m tools.check` passed lint,
formatting, Pyright, 251 tests (245 passed, 6 skipped), and frontend build.
The four explicit loopback streaming tests passed separately; `git diff --check`
also passed. No live Diki/Anki request or personal-data mutation was performed.
The original stash remains available. No commit, push, or cloud resource creation
was performed. The owner clarified that deployment is a later goal, outside the
restoration/compatibility-update request.

### Subsequent local container verification

On 2026-11-22, the owner requested an image while configuring the Northflank
service. GitHub `main` and the clean local checkout both contained `089a609`.
Built `diki-remote:089a609` with:

```bash
docker build --platform linux/amd64 -f deploy/northflank/Dockerfile -t diki-remote:089a609 .
```

The default entrypoint then passed a local smoke test under a 256 MiB memory limit:
health returned protocol 2, unauthenticated status returned 401, authenticated
status reported an empty queue and zero upstream requests, and shutdown succeeded.
The disposable test container used external networking disabled and a temporary
`/data` mount; no personal data or production secret was used. This verifies local
image build/startup, not persistent-volume recovery, remote fetch performance, or
Northflank deployment. No image was pushed to a registry. Northflank's Combined
service can build directly from the committed Dockerfile using context `/` and
location `/deploy/northflank/Dockerfile`.

### Manual live verification — 2026-11-23

The owner deployed `089a609` with persistent `/data`. `replenish` reused saved HTML
and imported an 11,446-byte recording. An explicitly requested separate-agent test
then submitted `Standoff` and `Eggnog` sequentially, waited 60 seconds each, pulled,
and verified newly downloaded HTML/MP3 sizes, digests, meanings, and recording
provenance. Four upstream requests produced both pairs; ACKs reported zero cleanup
pending and the node retained no payloads. Source queues stayed unchanged. This
verifies the original manual path, not live operation of the new scheduler.
