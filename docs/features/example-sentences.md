# Example sentences in Anki notes

Implemented 2026-12-10. The [Diki contract](../contracts/diki.md#example-sentences)
owns the appearance, selection, and matching rules.

## Approved appearance and selection

For each selected Polish translation row, use at most its first Diki example.
Display the selected Polish translation(s) as the row label, then the English
example and its Polish translation when available. Do not fabricate missing
translations. Escape dictionary text before adding presentation markup, leave
apostrophes and quotation marks literal in text, preserve capitalization, and
bold the first matching English form in each example.
Try the saved headword, then Diki's alternative headwords in dictionary order;
for each, recognize common regular plurals/third-person, `-ing`, and `-ed`
spelling changes. This intentionally does not guess irregular forms or synonyms.
Preserve Diki's case-sensitive headword distinctions. If a Polish translation
maps to multiple Diki rows, use the first matching row in parser order.
For recognized phrases, inflect only the leading lexical head and keep the rest
anchored (`close in` → `closing in`; `nugget of wisdom` → `nuggets of wisdom`,
not `nugget of wisdoms`). Diki's `sb`/`sth`/`somebody`/`something` placeholders
can be omitted or replaced by a short object phrase.

The collapsed `hint:sentences` field uses `66.666%` font size. Card CSS colors
the Polish labels dark green in light mode and soft green in night mode; the
English examples similarly switch from dark to soft blue. The Polish example
inherits the card text color in light mode and stays white in night mode.
These rules override the inline colors on existing sentence fields, so changing
themes needs no backfill and does not change audit results. The enclosing note
template provides the reveal. An empty field produces no reveal.

The visual trial is note `take` (`1796853294667`) in `English::test`; it has
examples for `zabierać` and `przyjmować`, including bold `Take`/`take`. This is a
live personal note, not a committed fixture.

The theme rules were applied to all three supported Anki note types. Browser
checks of Anki's rendered `take` card confirmed both palettes. Live template
checks confirmed the reveal in both card directions and no reveal for an empty
`sentences` field.

## Existing-note audit and backfill

`python -m tools.audit_sentence_coverage` reads the three normal vocabulary note
types from Anki and integrity-verified retained Diki HTML. The audit and backfill
exclude notes whose cards are all in `English::test` or its subdecks. A note with
any card in a regular deck remains in scope. The audit prints aggregate counts by
default. `--details` includes per-note status and candidate HTML
along with the stored sentence HTML and, when a populated field could be
compared, `sentenceHtmlExactMatch` for debugging. The audit does not write
to Anki, change the cache, fetch Diki, or save a personal-data report file.

For a populated `sentences` field, sentence compatibility means that the current
parser and production renderer reproduce the stored Polish labels, English and
Polish example text, row order, line breaks, and bold emphasis. The comparison
parses both HTML fragments, so entities such as `&#x27;` match literal
apostrophes. It also disregards decorative colors, font sizes, and plain span
and italic wrappers, and treats `<strong>` like `<b>`. Missing/unusable Diki
HTML or translations that cannot be recovered unambiguously make the field
unverifiable. An empty or whitespace-only field is skipped for compatibility,
even when Diki has an example; it still contributes to coverage counts.

The live audit excluded two test-deck notes and checked 2,289 notes. All 1,160
populated fields matched: 1,145 had identical HTML, and 15 used equivalent quote
entities. The remaining 1,129 fields were empty. The audit changed no notes.

`python -m tools.sentence_fields_setup` previews model changes; pass `--apply` to
add a missing `sentences` field to the image model and install conditional hints
and theme-aware styling on all three supported models. The styling travels with
the note type after Anki sync. `python -m tools.populate_sentence_fields` is also
a dry run; pass `--apply` to write only fully boldable candidates with empty
sentence fields. It verifies the active profile and note contents before writing,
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
notes had a boldable headword in every candidate example. At the time, the image
model had no `sentences` field.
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
additional-sentences section. The `sentenceFieldCompatibility` results are
`match`, `mismatch`, `unverifiable`, and `skipped_empty` in the summary and
per-note details.

The main-app creation and refresh path now generates the same meaning-linked field
from cached Diki HTML. Empty results remain empty; unavailable source HTML during
an existing-note refresh does not erase its current sentence field. Structural or
uncertain cases are recorded once in the Diki sentence-example diagnostics log
without storing raw HTML or Polish note content.
