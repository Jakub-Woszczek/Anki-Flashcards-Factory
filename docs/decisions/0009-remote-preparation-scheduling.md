# ADR 0009: Automatic remote preparation with immediate background import

Date: 2026-11-23. Status: accepted and implemented locally; worker rollout separate.

Updated 2026-11-24: [ADR 0010](0010-existing-note-html-coverage.md) supersedes the
explicit-export-only/no-startup-Anki-scan part of decision 3. Startup now displays
saved coverage first, then reconciles the inventory with Anki in the background.
The scheduling, priorities, and transfer rules below remain in force.

Updated 2026-12-01: automatic preparation now includes complete source files.
The first 100 occurrences remain the highest-priority buffer, existing-note HTML
coverage is second, and the remaining source words are third. Both source tiers
include direct Diki pictures and advertised verb-form recordings as well as HTML
and main pronunciation. This supersedes the former automatic-submission cap.

Updated 2026-12-10: existing notes without a stored picture also get independent
Diki picture jobs at backlog priority. The HTML coverage tier itself stays
HTML-only; this adds cache preparation for the existing-note image workflow.

## Decision

1. Prepare all pending vocabulary, prioritizing the first **100 pending nonempty
   occurrences in every vocabulary file**,
   in source order, selecting before deduplication. Invalid/duplicate occurrences
   consume positions; failures do not extend the window. The downloader never
   consumes source queues.
2. Both source tiers include HTML, advertised main pronunciation, available
   past-tense/participle recordings, and directly advertised vocabulary pictures
   from the selected English entry. Existing parsers, casing, and recording
   selection apply. External image searches remain interactive. Reconcile
   asynchronously at startup and after successful source advancement: save,
   discard, custom-card completion, and successful removal retry. Unresolved/failed
   operations and review-only saves do not advance the window. Notifications may
   coalesce into a scan of current files.
3. Existing-note coverage uses a one-time exported English inventory, following
   the documented normal note-type scope and excluding Diki-missing/image-only
   types. Export is explicit/read-only, reports unprocessable values, and never
   modifies notes. Ordinary startup does not scan Anki.
4. At coverage priority, request **only missing HTML** for that inventory, reusing
   partial local coverage.
   Eligible buffer jobs precede eligible coverage jobs, which precede eligible
   remaining-source jobs. FIFO applies within each priority. Resource goals retain
   their own priority: adding source audio does not promote it to HTML coverage
   priority. Follow-up generations can reuse the retained HTML after ACK. Running
   HTTP requests are not preempted; retries, cooldowns, and storage/failure limits
   remain. The daily HTTP-attempt default is 800; the independent active-runtime
   budget remains 3,600 seconds/day, including pacing waits.
   The same read-only inventory identifies valid English words with at least one
   note lacking a stored image. Queue their advertised pictures from verified
   retained HTML at backlog priority; a word in a source queue follows its source
   tier. Inventories predating this field remain usable for HTML coverage. Image
   jobs reuse the existing protocol and transfer workflow without writing to Anki.
5. At application startup, perform one finite drain of ready job generations
   captured by the server. Do not wait/poll for jobs that finish later. Source
   workspace changes do not start another drain.
6. Download each batch into its durable journal, validate it, **immediately merge
   into cache, verify, and ACK in the same background task**. Existing short cache
   locks/atomic writes are sufficient. There is no exit-time import or deliberately
   deferred ACK; the owner explicitly rejected that proposed design.
7. Exit signals cancellation without joining remote network waits. Interrupted
   downloads/imports/ACKs recover from journals next launch. Existing Anki sync is
   separate and unchanged.
8. Preserve retained rolling snapshots without routine refresh. Automatic imports
   keep valid local snapshots that appeared after submission, validate recording
   provenance against retained HTML, and durably record reconciliation before ACK.
   Original remote bytes remain staged until ACK. Changed audio-only HTML context
   is still an error, not permission to guess.

## Resource goals and compatibility

A word's missing resources can be shared by multiple goals. Promote source-backlog
work as it enters a buffer. Promote queued/running coverage goals when higher-priority
buffer audio becomes required. Never mutate an issued manifest: ready/batched/delivered
HTML-only work can gain audio through a new generation, reusing retained HTML or
Mac-supplied recording URLs. Duplicate old ACKs cannot delete newer work.

Form recordings and pictures are independent URL-addressed jobs derived from
already retained Mac HTML. Newly imported HTML triggers reconciliation; media
finishing after the finite startup snapshot is imported on a later launch. Image
plans bind the original query, HTML digest, direct JPEG URL, and discovery version;
Mac import revalidates the selected-entry advertisement before transferring bytes.
JPEGs use the existing 800-pixel image normalization/candidate cache, not a separate
picker. Commit assets/metadata durably and read them back before ACK. Confirmed
404s have durable HTML/version-bound missing-picture receipts. Failures do not
block a word's HTML/audio job; image attempts share the worker's global limits.

Authenticated status retains `schedulingVersion: 1` and adds
`sourceBacklogVersion: 1` and `imagePlansVersion: 1`. Ordinary payloads remain
protocol 2; batches containing pictures use protocol 3, with protocol-1/2 recovery
preserved. The base status/health protocol remains 2. Preserve manual
submit/status/pull behavior.
An old worker produces a clear scheduling error instead of semantic fallback.
Accepted-goal receipts avoid repeated submissions but do not count as local cache
coverage or authorize automatic replay after volume loss/cache deletion. Terminal
failed jobs and deliberate redownloads retain their explicit recovery flags.

See [remote preparation](../features/remote-downloads.md) and
[offline coverage](../features/offline-cache.md). This refines ADR 0003/0004 without
changing dictionary identity, translation selection, or stored-field contracts.
