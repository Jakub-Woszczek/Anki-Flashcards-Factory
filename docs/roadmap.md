# Future work and deferred discussions

Last updated: 2026-12-03.

This is a small record of future work explicitly mentioned by the owner during
the handbook walkthrough. Entries are not an implementation authorization or an
ordered delivery schedule. Current intent is documented in the linked contracts;
walkthrough progress lives in [review.md](review.md).

The owner's informal reminders live in [Loose thoughts and possible work](todo.md).
They are not specifications, priorities, implementation plans, or authorization
to implement. This roadmap provides broader context for future discussions.
Implemented work belongs in the [feature documentation](features.md), including
[file-backed queues (`Q-001`)](features/vocabulary-queues.md),
[save confirmation (`S-001`)](contracts/anki.md#acknowledged-creation-with-failed-follow-up-confirmation),
and [maintenance/tooling (`L-001`, `T-001`, `T-002`)](features/maintenance-and-tooling.md).

## Optional simplification: remove unfinished-word drafts (`Q-002`)

The owner rarely interrupts processing a word, and re-selecting unsaved
translations is little effort. Draft autosave/resume is a rarely used convenience
with little effect on the core workflow.

Status: possible simplification, not a firm removal requirement. The Q-001 refactor
retained entry-bound drafts; `Q-002` remains an optional thought in [todo.md](todo.md).

This concerns per-word UI drafts, not the reusable Diki cache or durable save
verification/recovery records. See
[draft expectations](features/vocabulary-queues.md#unfinished-word-drafts).

## Historical-note reconciliation to current Diki parser output

Owner clarification on 2026-12-03: **Diki compatibility means that running the
current Diki HTML parser over the retained HTML for an in-scope Anki note should
reproduce the corresponding content actually stored in that note.** As parsing
features change, historical notes may need to be reconciled to the new output.
This applies beyond manually authored notes: any older note can become incompatible
with an evolved parser.

The read-only headword audit found 2,290/2,290 exact matches after four
casing-only corrections. A subsequent one-time Polish translation reconciliation
completed on 2026-12-08; its final audit found 2,278 complete Polish matches, no
no-match notes, and 12 empty fields queued by the owner for manual recreation. See
the [Diki compatibility feature](features/diki-compatibility.md) and its
[completion record](archive/diki-translation-reconciliation-2026-12-08.md).

Status: the owner-directed Polish translation pass is complete and the read-only
audits remain active. Full compatibility across all note fields is still future
work; define target contracts and review rules for each remaining parser-produced
field before a future rewrite. The current per-word refresh feature remains useful
and its eventual removal is not decided.

The deck-preservation bug found during this walkthrough was corrected in code/test
commit `60cdb9f` for future updates. Historical deck moves are accepted as-is and
are not a restoration task within this cleanup idea.

## Future discussion: word definitions and LLM ideas

The original LLM integration helps the owner quickly understand an English word
and reconcile diverse Polish meanings. The owner has newer ideas involving word
definitions, but explicitly deferred their explanation and design.

Status: future discussion only. No definition field, generation format, prompt
redesign, persistence, or provider expansion has been specified. See the
[LLM assistance purpose](features/llm-assistance.md).

## Coverage goal: dictionary data for existing Anki vocabulary

The owner's cache goal includes gradually collecting reusable HTML for words
already stored in Anki, so future compatibility checks and refinements do not
re-download the same source on each run.

Implemented locally on 2026-11-23: an explicit one-time normal-note word inventory,
missing-HTML coverage jobs below recurring first-100-entry windows in every source,
and automatic startup transfers with immediate background cache import/ACK.
Existing retained HTML is reused. Full corpus population remains an operational
goal, not a claim of completed coverage; updated worker deployment and a successful
inventory export/reconciliation are needed. Since 2026-11-24, saved-first strict
HTML statistics and a manual-review list are implemented, followed by one
background Anki/inventory/index comparison per launch. See
[strict HTML coverage](features/offline-cache.md#strict-coverage-for-existing-anki-notes),
[remote scheduling](features/remote-downloads.md)
and [ADR 0009](decisions/0009-remote-preparation-scheduling.md).

Since 2026-12-01, the remaining source vocabulary forms a third, lowest-priority
tier. Both source tiers include direct Diki pictures and advertised form audio;
the existing-note inventory continues to request missing HTML only.

## Completed: example sentences in Anki notes

The approved stored-field appearance and meaning-linked selection rules are
implemented in the main workflow and Anki templates. A guarded backfill populated
and verified 1,160 eligible existing notes; 77 candidates with uncertain bolding
remain optional for future review. See the [Diki sentence contract](contracts/diki.md#example-sentences)
and [feature record](features/example-sentences.md).

## Deferred follow-up: existing-note image workflow

Source: owner's explanation of default note types and candidate marking in
interview batch 7.

Optional image-type creation during main word processing was separately scoped
and implemented after the 2026-11-28 image-source research. See
[new-note image authoring](features/image-authoring.md).

The [one-time migration](features/image-authoring.md#existing-note-migration--2026-12-12)
added images to existing notes with one or more meaning-matched cached pictures.
The [trial layout](decisions/0013-trial-picture-layout.md) will be revisited after
the owner has used it.

Current building blocks exist: the image note type/template and the `IMAGE`
candidate tag. The owner started evaluating candidates only partway through the
collection's history. An untagged note has not necessarily been evaluated.

Status: interactive existing-note image selection and replacement remain open.
Do not infer an automatic-conversion design from the candidate tag.

See [default note workflow and image candidates](contracts/anki.md#default-note-workflow-and-image-candidates).

## Open decision: selection-only Polish translations

The owner rarely uses text editing in the new translation UI and is leaning
toward only selecting original extracted Diki strings, eventually removing
editing/custom additions from the normal workflow to support Polish compatibility.

Status: **tentative; owner needs time to think**. This is not an accepted removal
requirement or an implementation task. Retain the current UI and return to the
decision later. See [the Diki contract](contracts/diki.md#tentative-direction-selection-only-translations).

## Low-priority convenience: alternate-headword chooser

When Diki presents several genuine headwords for the relevant entry, any of them
is acceptable. The owner considers a chooser nice to have, with low importance.

Status: optional improvement; not a prerequisite for Diki compatibility.
See [multiple genuine headwords](contracts/diki.md#multiple-genuine-headwords).

## Specification-to-implementation gaps

Original-source consumption and deliberate discard were implemented in Q-001.
Dictionary-headword-first matching and case-preserving resolution were subsequently
implemented on 2026-11-21 after the Basel/lead-astray investigation; see
[ADR 0005](decisions/0005-diki-headwords-and-case.md). Remaining import-artifact
rules and Polish compatibility details are recorded beside their rules in
[vocabulary queues](features/vocabulary-queues.md#book-content-and-remaining-decisions)
and the [Diki contract](contracts/diki.md#implementation-evidence-and-gaps).
They have not been prioritized into an implementation plan during this walkthrough.

## Parked historical content

Mixed image/substitution formats in `English::Diki_missing` are background evidence,
not an active cleanup project. The owner explicitly asked to keep those details
off the main walkthrough's path. Do not convert them into feature requirements
or prioritized fixes without a future request.
