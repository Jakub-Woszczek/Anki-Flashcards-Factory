# Feature map and specification coverage

Last updated: 2026-12-11.

This is a living capability inventory. "Present" means observed in code or live
Anki where noted, not that every path meets its intended contract or was freshly
tested. Specification status and implementation status are separate.

| Capability | Purpose / owner intent | Implementation and specification state |
| --- | --- | --- |
| Dictionary CLI and capture | Resolve the Diki English entry, show usage examples, and append chosen vocabulary | Present; browser/CLI preserve resolved casing, distinguish case-specific meanings, and parse alias resolutions from HTML fetched at the selected headword's Diki link. [ADR 0005](decisions/0005-diki-headwords-and-case.md), [ADR 0012](decisions/0012-canonical-headword-html.md). Source: `tools/diki_lookup.py` |
| Word intake and processing | Consume main/book files as pending queues | `Q-001` implemented: discover/open live files, consume exact current occurrences, preserve concurrent capture and recover interrupted removals. Upload/paste, queue editing/creation/deletion retired. [Rules](features/vocabulary-queues.md) |
| Keyboard word processing | Process vocabulary and dictionary choices with the keyboard | Cmd+Enter creates/updates, Cmd+E discards, WASD/arrows move among translations and Diki alternatives, and unresolved lookup autofocuses with Enter submission. [Shortcuts](features/vocabulary-queues.md#keyboard-workflow), [lookup focus](features/diki-results.md#keyboard-lookup-and-choices) |
| Translation curation | Choose a diverse, useful set of Diki translation strings | Present; human selection confirmed. Editing/custom additions present, possible selection-only direction not final. [Diki contract](contracts/diki.md) |
| Diki result recognition | Distinguish English→Polish entries, choices, collocations, and missing/unknown results | Shared structural detection, separate spelling/related/headword choices, canonical-headword HTML verification with visible fetch failures, and durable unknown-layout diagnostics. [Feature](features/diki-results.md), [ADR 0007](decisions/0007-diki-result-recognition.md), [ADR 0012](decisions/0012-canonical-headword-html.md) |
| Anki target routing | Choose global and per-source destinations by note type, retaining one-card overrides | Implemented: home-screen editor, profile-scoped deck IDs, one-card overrides for new and existing notes, and verified destinations/retries. Existing-note updates move all sibling cards together. [Behavior and code map](features/anki-target-routing.md), [current collection](contracts/anki.md#current-organization--2026-11-29) |
| Existing-note refresh | Gradually clean older manual translations through deterministic Diki selection | Present; selected-entry alternative headwords find existing notes while preserving English spelling and learned-card identity. Full current/proposed fields are compared, including retained image fields; destination overrides move all note cards together. Type conversion is refused if it cannot preserve history. [Feature](features/existing-note-refresh.md), [ADR 0008](decisions/0008-diki-entry-alternatives-and-existing-notes.md) |
| Diki compatibility audit and reconciliation | Keep saved notes consistent with the current Diki HTML parser as it evolves | Read-only headword and Polish compatibility audits remain active. The one-time Polish reconciliation is complete: 124 of 133 prior no-match fields were updated and 9 already matched; the final audit found 2,278 complete matches, 12 empty fields, and no no-match notes. Broader compatibility for other note fields remains future work. [Feature and results](features/diki-compatibility.md), [completion record](archive/diki-translation-reconciliation-2026-12-08.md), [Diki contract](contracts/diki.md#diki-compatibility) |
| Save completion and recovery | Complete processed entries with useful feedback | `S-001` implemented: acknowledged creation with unavailable confirmation warns precisely and advances; actual mismatches/updates remain strict. Local source-removal failure has an explicit restart-safe retry |
| Tag/flag review | Revisit items marked during study for later editing, deleting, or reconsideration | Present; red/orange both mean attention needed. Exact completion behavior remains open. [Feature](features/marked-note-review.md) |
| LLM assistance | Quickly understand words and disparate Polish alternatives | Present via optional Gemini integration; purpose confirmed. [Feature](features/llm-assistance.md) |
| Resource cache and prefetch | Offline additions plus reusable source data for old-note checks | Automatic complete-source preparation: first-100 buffers, existing-note HTML coverage, then remaining vocabulary; both source tiers include audio/forms/direct pictures. Population/worker rollout is separate. [Feature](features/offline-cache.md) |
| Existing-note HTML coverage | See strict entries coverage and manually review other HTML categories | Percentage bar/count legend with separate missing/unusable HTML; category-filterable note list hides missing downloads by default. Saved-first startup statistics, then one background Anki/inventory/local-index comparison. Background cache/note scans show [measured loading progress](features/offline-cache.md#loading-progress). [Feature](features/offline-cache.md#strict-coverage-for-existing-anki-notes), [ADR 0010](decisions/0010-existing-note-html-coverage.md) |
| Remote dictionary preparation | Fetch while the Mac sleeps and import completed work in background | Three priority tiers, tier-aware form audio, independent Diki picture transfers into the offline picker, one finite startup drain/import/ACK, and recovery. Daily HTTP-attempt default 800; worker redeployment required. [Feature](features/remote-downloads.md#full-source-preparation--2026-12-01) |
| Existing-note picture downloads | Prepare Diki pictures for existing notes without a stored picture | Northflank downloads direct images from retained Diki entries at backlog priority, and the Mac imports them into the shared image cache. [Backfill](features/remote-downloads.md#existing-note-picture-backfill--2026-12-10) |
| Node connection status | See whether the remote API is reachable and authenticated | Header status button checks on appearance/click, with independent short-timeout status requests and no dictionary fetching. [Details](features/remote-downloads.md#node-connection-indicator) |
| Separate code/data storage | Keep mutable vocabulary, resources, and recovery data out of code commits | Implemented: one required `ANKI_FACTORY_DATA_DIR`; durable data including HTML/MP3 and SQLite is versioned separately. [Layout and migration](features/data-storage.md) |
| Pronunciation audio | Obtain relevant-word audio; either dialect acceptable | Present. British-first is historical fallback, not a hard preference. [Diki contract](contracts/diki.md#pronunciation-audio) |
| Verb forms | Add meaning-appropriate past forms with individual pronunciation audio | Implemented: collapsed **past forms** with click-to-play audio, compact simple forms or a three-row dialect grid, a dedicated two-direction note type/deck, optional pictures, remote preparation, and diagnostics. [Feature](features/verb-forms.md), [existing-note migration](features/verb-forms.md#existing-note-migration--2026-12-10) |
| Example sentences | Add one meaning-linked Diki usage example per selected Polish translation row | Implemented in main-app create/refresh, preview, and conditional Anki reveals; guarded backfill wrote and verified 1,160 existing notes, preserving populated fields and leaving 77 uncertain matches for review. [Feature and audit](features/example-sentences.md), [Diki contract](contracts/diki.md#example-sentences) |
| Field-contract audit | Incrementally establish predictable stored content for future refinement | Present; only `en_word` syntax currently defined/audited. [Field contracts](../note-data-contracts.md) |
| Image candidate marking | Mark words that might later suit image cards | Present as `IMAGE`; partial evaluation coverage. The one-time migration used meaning-matched cached images rather than tags |
| Existing-note image migration | Add cached pictures matching the saved Polish translations | One-time migration completed for 218 notes across the ordinary and verb-form types, including 25 with multiple matching pictures. [Migration](features/image-authoring.md#existing-note-migration--2026-12-12) |
| Experimental image search | Compare real image-note vocabulary across image providers and query strategies | Read-only unseen-note sampling; Unsplash/Pixabay with five results per search; direct versus local-Llama queries; shared quota guards, cached Markdown, and one-note-per-page Typst PDF grid. Historical four-provider run retained. [Experiment](features/image-search-benchmark.md) |
| Optional new-note images | Choose one useful picture while processing a new word, or continue without an image | Diki pictures are filtered by selected Polish translations and rechecked on save; Unsplash/Pixabay and optional local-Llama search remain available. Shared trial layout, 800 × 800 bounds, and verified Anki media saving. [Feature](features/image-authoring.md) |
| Per-word draft recovery | Convenience when leaving before completing one word | Present but rarely useful; redoing selections is acceptable. Optional simplification `Q-002` |
| Older raw/prepared-file preprocessing | Formerly prepare whole Diki-compatible English lists before note creation | Retired 2026-11-19 (`L-001`): code, CLI option, tests, and vocabulary directories removed. Per-word browser/CLI resolution remains |
| Maintenance and quality tooling | Retire obsolete paths and keep local checks repeatable and offline | Completed legacy cleanup (`L-001`/`T-001`), guarded runner (`T-002`), repository hygiene, hooks, and macOS CI. [Details](features/maintenance-and-tooling.md) |

## Deferred features and open decisions

The [roadmap](roadmap.md) records broader old-note cleanup, image-note workflows,
newer definition/LLM ideas, and the tentative selection-only
translation direction. They are not automatically accepted implementation tasks.
The owner's loose thoughts are in [todo.md](todo.md); they are not specifications,
priorities, implementation plans, or authorization to implement.

## Completed development and evidence

Completed items leave the todo list and are documented with the relevant feature.
Contracts and ADRs retain ownership of detailed rules and decisions.

| Completed | Change | Documentation |
| --- | --- | --- |
| 2026-12-12 | Scoped the new-note Diki picker and save validation to the entry bundles matching selected Polish translations | [Diki pictures first](features/image-authoring.md#diki-pictures-first) |
| 2026-12-12 | Migrated the final three notes after confirming that a repeated Polish translation still qualifies its pictured Diki entry | [Translations repeated across Diki entries](features/image-authoring.md#translations-repeated-across-diki-entries) |
| 2026-12-12 | Added 58 matching pictures to 25 existing notes and applied a trial gallery layout to new image saves | [Multiple matching images](features/image-authoring.md#multiple-matching-images), [ADR 0013](decisions/0013-trial-picture-layout.md) |
| 2026-12-12 | Added pictures to 190 notes with one matching cached image; converted 181 ordinary notes and preserved both cards and review history | [Existing-note image migration](features/image-authoring.md#existing-note-migration--2026-12-12) |
| 2026-12-11 | Accepted Diki PNG image bodies despite `.jpg` URLs, split image validation errors, and added explicit retry for failed image jobs | [Remote Diki downloader](features/remote-downloads.md#full-source-preparation--2026-12-01) |
| 2026-12-10 | Added remote picture downloads for existing Anki notes without a stored picture | [Existing-note picture backfill](features/remote-downloads.md#existing-note-picture-backfill--2026-12-10) |
| 2026-12-10 | Migrated 25 eligible vocabulary notes and moved their 50 existing cards to `English::9#-verb-forms`, preserving scheduling and review history | [Existing-note verb form migration](features/verb-forms.md#existing-note-migration--2026-12-10) |
| 2026-12-08 | Re-reviewed the 133-note no-match bucket with meaning-equivalent matching and batches of up to 10; 124 fields updated, 9 already matched, and all 133 now audit as complete | [Diki compatibility](features/diki-compatibility.md#semantic-re-review-of-the-no-match-bucket--2026-12-08) |
| 2026-12-06 | Reconciled the unambiguous no-match note `hell of a` using exact parsed Diki translations and the guarded one-field updater | [Diki compatibility](features/diki-compatibility.md#single-no-match-note--2026-12-06) |
| 2026-12-05 | Verify cached Diki HTML provenance and fetch the selected headword's page after alias resolution; fail clearly when canonical HTML is unavailable | [Diki results](features/diki-results.md), [offline cache](features/offline-cache.md), [ADR 0012](decisions/0012-canonical-headword-html.md) |
| 2026-12-03 | Added per-card destination selection for existing-note updates, moved all cards together, and refused note-type conversion when learning history cannot be preserved | [Existing-note refresh](features/existing-note-refresh.md), [routing](features/anki-target-routing.md) |
| 2026-12-01 | Added complete-source preparation below first-100 buffers and Anki HTML coverage, tier-aware form audio, remote Diki pictures/offline picker reuse, and an 800-request daily default | [Full-source preparation and verification](features/remote-downloads.md#full-source-preparation--2026-12-01) |
| 2026-11-30 | Included the shared image/verb-form parser modules in the worker image and added a build-time import check; verified Linux/amd64 startup locally | [Worker image import coverage](features/remote-downloads.md#worker-image-import-coverage--2026-11-30) |
| 2026-11-29 | Made the approved collapsed **past forms** reveal and manual form-audio controls the authoring default after the `shrink` test-note trial | [Collapsed forms](features/verb-forms.md#collapsed-past-forms-and-manual-pronunciation) |
| 2026-11-29 | Added meaning-linked verb-form authoring, dedicated model/routing, cached per-form recordings, remote preparation, and edge-case reporting | [Verb forms](features/verb-forms.md) |
| 2026-11-29 | Removed the completed root implementation plan and replaced its references with maintained feature documentation | [Implementation-plan retirement](features/maintenance-and-tooling.md#completed-implementation-plan-retirement) |
| 2026-11-29 | Added editable global and per-source note-type routing, preserved one-card overrides, and defaulted custom cards to the Diki-missing type/destination | [Routing behavior, obsolete-name audit, and code map](features/anki-target-routing.md) |
| 2026-11-29 | Consolidated historical Anki batches into the owner's numbered/renamed decks and deleted 28 verified-empty source decks, preserving 4,269 cards and 2,366 notes | [Collection migration](features/maintenance-and-tooling.md#collection-deck-consolidation--2026-11-29), [current deck mapping](contracts/anki.md#current-organization--2026-11-29) |
| 2026-11-28 | Added guarded word save/discard shortcuts, spatial WASD/arrow selection, visible focus/hints, and Diki lookup autofocus/Enter submission | [Keyboard workflow](features/vocabulary-queues.md#keyboard-workflow), [Diki lookup](features/diki-results.md#keyboard-lookup-and-choices) |
| 2026-11-28 | Integrated optional new-word images, direct Diki discovery, provider picker, local query help, phone-size normalization, and verified image-note saving | [Optional image authoring](features/image-authoring.md) |
| 2026-11-28 | Benchmarked ten unseen words on Unsplash/Pixabay with five images, genuine local-Llama queries, shared quota guards, and a matching PDF grid | [Local-Llama image benchmark](features/image-search-benchmark.md#two-provider-local-llama-run--2026-11-28) |
| 2026-11-27 | Added experimental read-only Anki image-note sampling and a four-provider visual Markdown benchmark; executed 10 notes with direct and meaning-aware queries | [Image-search experiment](features/image-search-benchmark.md) |
| 2026-11-25 | Added ready HTML totals/category counts and separate audio-only counts to remote status, with local backfill of existing jobs | [Ready HTML categories](features/remote-downloads.md#ready-html-categories--2026-11-25) |
| 2026-11-24 | Raised the remote worker's daily Diki HTTP-attempt default from 100 to 400 | [Daily request limit](features/remote-downloads.md#daily-request-limit--2026-11-24) |
| 2026-11-24 | Added real per-stage loading bars and processed/remaining counts; moved pending-list coverage out of the HTTP request into a coalesced background scan | [Loading progress](features/offline-cache.md#loading-progress) |
| 2026-11-24 | Added strict existing-note HTML category coverage, manual-review list, and saved-first startup reconciliation; simplified Offline downloads text | [Existing-note HTML coverage](features/offline-cache.md#strict-coverage-for-existing-anki-notes), [ADR 0010](decisions/0010-existing-note-html-coverage.md) |
| 2026-11-23 | Added the header Node health/check button beside Anki and Gemini | [Node connection indicator](features/remote-downloads.md#node-connection-indicator) |
| 2026-11-23 | Implemented automatic 100-entry buffers, resource-aware priority scheduling, one-time HTML inventory, and one startup drain with immediate import/ACK | [Remote scheduling](features/remote-downloads.md#automatic-scheduling--2026-11-23), [ADR 0009](decisions/0009-remote-preparation-scheduling.md) |
| 2026-11-22 | Restored and ported the stashed Northflank downloader to current imports, paths, and dictionary recognition while retaining queue/transfer behavior | [Remote downloader](features/remote-downloads.md) |
| 2026-11-22 | Matched existing notes by genuine Diki alternatives, based on the anesthetic/anaesthetic case; preserved spelling, selections, and refresh verification | [Existing-note alternatives](features/existing-note-refresh.md#alternative-headword-matching), [ADR 0008](decisions/0008-diki-entry-alternatives-and-existing-notes.md) |
| 2026-11-22 | Added shared Diki result detection, distinct related/headword choices, and unknown-layout diagnostics | [Diki result recognition](features/diki-results.md) |
| 2026-11-22 | Repaired the stale local `diki` shell launcher and moved virtualenv entry points; audited checkout-dependent integrations | [Checkout relocation](features/maintenance-and-tooling.md#checkout-relocation-and-shell-launchers) |
| 2026-11-22 | Separated and migrated durable data, centralized paths, retired deprecated temporary audio, and regenerated scheduler configuration | [Data storage](features/data-storage.md), [ADR 0006](decisions/0006-separate-data-root.md) |
| 2026-11-19 | Retired whole-list preprocessing (`L-001`), obsolete live tests (`T-001`), and other approved legacy paths | [Maintenance and retired workflows](features/maintenance-and-tooling.md) |
| 2026-11-19 | Enforced offline checks (`T-002`) and added repository quality tooling | [Tooling feature](features/maintenance-and-tooling.md#enforced-offline-test-boundary-t-002), [verification guide](development.md) |
| 2026-11-21 | Live source queues (`Q-001`), source-only discard, and existing-note UX simplification | [Vocabulary queues](features/vocabulary-queues.md) |
| 2026-11-21 | Fixed Basel/lead-astray resolution and preserved meaningful casing | [Diki contract](contracts/diki.md#resolution-and-case--accepted-2026-11-21), [ADR 0005](decisions/0005-diki-headwords-and-case.md) |
| 2026-11-21 | Continued after acknowledged creation with unavailable confirmation (`S-001`), with local-only queue-removal retry | [Save completion](contracts/anki.md#acknowledged-creation-with-failed-follow-up-confirmation), [queue workflow](features/vocabulary-queues.md#save-confirmation) |
| 2026-11-22 | Separated loose todo thoughts from completed feature records and established documentation ownership rules | [Handbook organization](features/maintenance-and-tooling.md#handbook-and-todo-organization) |
| 2026-11-22 | Extracted the translation editor from the workspace, retaining editing/custom translations and draft persistence | [Frontend refactor](features/maintenance-and-tooling.md#translation-editor-extraction) |
| 2026-11-22 | Removed orphaned functional-test input and the standalone GIMP template from Git | [Retired files](features/maintenance-and-tooling.md#retired-standalone-files) |

On 2026-11-21, `Q-001` replaced SQLite word snapshots with live source queues.
Discard replaces skip/keep-existing; duplicate-note deletion was retired in favor
of update-in-place. The owner-approved 25 SQLite-only entries were appended to
the main file before local queue migration. See [queue evidence](features/vocabulary-queues.md#migration-and-verification-evidence).

Recent milestones and commits are in the
[history baseline](review.md#repository-evidence-baseline). They include browser/
SQLite migration, examples, offline prefetch, fetching isolation, incremental
contracts, verified source cleanup, and the deck-preservation correction.

Historical data operations are identified separately from software features.
The [2026-11-19 cleanup](features/maintenance-and-tooling.md#legacy-code-cleanup-and-obsolete-tests-t-001)
also retired manual index-maintenance commands, standalone inspection helpers,
direct-folder audio export, unused Anki wrappers, and their obsolete tests.
Existing code and past plans remain evidence rather than automatic approval of
desired behavior. For remaining coverage/questions, use [review.md](review.md).
