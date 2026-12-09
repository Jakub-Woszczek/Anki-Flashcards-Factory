# Example sentences in Anki notes

Implemented 2026-12-10. The [Diki contract](../contracts/diki.md#example-sentences)
owns the appearance, selection, and matching rules.

## Approved appearance and selection

For each selected Polish translation row, use at most its first Diki example.
Display the selected Polish translation(s) as the row label, then the English
example and its Polish translation when available. Do not fabricate missing
translations. Escape dictionary text before adding presentation markup, preserve
its capitalization, and bold the first matching English form in each example.
Try the saved headword, then Diki's alternative headwords in dictionary order;
for each, recognize common regular plurals/third-person, `-ing`, and `-ed`
spelling changes. This intentionally does not guess irregular forms or synonyms.
Preserve Diki's case-sensitive headword distinctions. If a Polish translation
maps to multiple Diki rows, use the first matching row in parser order.
For recognized phrases, inflect only the leading lexical head and keep the rest
anchored (`close in` → `closing in`; `nugget of wisdom` → `nuggets of wisdom`,
not `nugget of wisdoms`). Diki's `sb`/`sth`/`somebody`/`something` placeholders
can be omitted or replaced by a short object phrase.

The collapsed `hint:sentences` field uses a soft-green Polish label (`#a9c9ad`),
soft-blue English example (`#a9bfe0`), white Polish example (`#ffffff`), and
`66.666%` font size. The enclosing note template provides the reveal; the field
does not add nested toggle markup. An empty field produces no sentence reveal.
Selected rows with no examples are omitted, and the whole field stays empty if no
selected row supplies an example.

The visual trial is note `take` (`1796853294667`) in `English::test`; it has
examples for `zabierać` and `przyjmować`, including bold `Take`/`take`. This is a
live personal note, not a committed fixture.

## Existing-note audit and backfill

`python -m tools.audit_sentence_coverage` reads the three normal vocabulary note
types from Anki and integrity-verified retained Diki HTML. It prints aggregate
counts only by default. `--details` includes per-note status and candidate HTML
for review. It does not write to Anki, change the cache, fetch Diki, or save a
personal-data report file.

`python -m tools.sentence_fields_setup` previews model changes; pass `--apply` to
add the missing `sentences` field to the image model and make the sentence hints
conditional on all three supported models. This keeps empty fields from adding
blank reveal spacing. `python -m tools.populate_sentence_fields` is also a dry
run; pass `--apply` to write only fully boldable candidates whose sentence fields
are still empty. It verifies the active profile and note contents before writing,
then reads every changed field back from Anki. Existing sentence content is never
overwritten. The backfill does not change note decks or other fields.

### Live result after phrase-aware matching — 2026-12-10

The read-only run checked 2,291 notes:

| Result | Notes |
| --- | ---: |
| Candidate examples available | 1,237 (54.0%) |
| Candidate notes whose every example contains a boldable headword | 1,160 |
| Example candidates with at least one English sentence lacking a match | 77 |
| Notes using first-row fallback for repeated Polish text | 60 |
| Notes whose selected rows contain no attached example | 1,053 |
| Missing or unusable retained HTML | 1 |

Coverage by model was 991/1,913 ordinary notes (51.8%), 245/377 image notes
(65.0%), and 1/1 verb-form note. Of these, 920 ordinary, 240 image, and 0 verb-form
notes currently have a boldable headword in every candidate example. The image
model has no `sentences` field yet.
Three notes already had nonempty sentence fields during the audit, including the
visual test note. The image model was subsequently given a `sentences` field and
conditional reveal. The guarded backfill wrote and verified 1,160 fields: 920
ordinary notes and 240 image notes. It left all 77 candidates with at least one
unmatched English headword for optional review, preserved the three existing
sentence fields, and skipped notes with no selected-row examples. Counts are a
point-in-time snapshot, not fixed expectations.

The audit only proposes candidates when exact saved Polish values can be matched
to parsed Diki translations. Ambiguous comma-separated parsing, custom/edited
Polish text, absent/unusable HTML, and unmatched Diki entries are reported rather
than guessed. When a repeated translation maps to several rows, the chosen
first-row fallback is recorded. Examples with no matching saved/alternate
headword or common regular inflection are surfaced because bold emphasis cannot be
applied automatically. Examples are not synthesized from Diki's separate
additional-sentences section.

The main-app creation and refresh path now generates the same meaning-linked field
from cached Diki HTML. Empty results remain empty; unavailable source HTML during
an existing-note refresh does not erase its current sentence field. Structural or
uncertain cases are recorded once in the Diki sentence-example diagnostics log
without storing raw HTML or Polish note content.
