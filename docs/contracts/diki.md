# Diki: content identity and curation contract

Last updated: 2026-12-03.

Specification status: the owner defines Diki compatibility relative to the current
HTML parser: running the current parser over retained Diki HTML for an Anki note
should reproduce the corresponding saved note content. English headword and Polish
selection compatibility goals, acceptable alternate headwords, human selection,
and the missing-entry definition/destination are confirmed. Recovering selected
text is sufficient; original sense-group identity is not required. Exact Polish
encoding and the tentative selection-only direction remain open. Historical
missing-note formats are outside the current review focus. Cache/snapshot policy
and dialect-neutral audio are recorded. Detailed fetching/layout rules and
remaining workflow expectations are still being reviewed.

Implementation status: original-cased English headword resolution is implemented
for browser/CLI processing (2026-11-21). Read-only audits check stored English
headwords, Polish translations, and sentence fields against current Diki parsing
and rendering. Sentence compatibility compares the text and structure of the
stored and generated fields.

Verification status: the original walkthrough used source inspection, an
owner-provided excerpt, and read-only Anki structure inspection. The later
Basel/lead-astray investigation explicitly compared live Diki query casing and
added offline regressions. A read-only `en_word` compatibility audit ran against
the active Anki profile and retained HTML on 2026-12-03. Four owner-authorized,
casing-only `en_word` corrections were read back, and the subsequent audit found
2,290/2,290 exact headword matches. Broader content reconciliation remains
unverified.

## Diki compatibility

**Diki compatibility is relative to the current parser version.** For an
in-scope note, running the current Diki HTML parser over the retained source HTML
associated with that note should reproduce the corresponding content saved in the
Anki flashcard. When the parser changes, older notes can become out of date with
that definition and may need a reconciliation pass against the new parser output.
This is the owner's definition, confirmed 2026-12-03. It describes a compatibility
goal and future reconciliation feature; it does not authorize automatic note edits.

The established content dimensions are:

- **English compatibility:** Anki's `en_word` uses a headword under which Diki
  represents the relevant entry, rather than merely the original lookup query or
  encountered inflection.
- **Polish compatibility:** comparing translations extracted from Diki HTML with
  stored `pl_translation` should allow code to identify which translation strings
  the owner selected, using predictable content/serialization rather than guesses
  about manually rewritten text.
- **Sentence compatibility:** for a populated `sentences` field, the current
  parser and production renderer must reproduce the stored text, row order,
  line breaks, and bold emphasis using retained Diki HTML and recoverable
  selected Polish translations. Equivalent HTML entities and decorative markup
  do not affect compatibility. Exact HTML equality is reported separately. Skip
  empty fields for compatibility, even if the renderer would produce an example;
  that is a coverage gap. If the HTML or selected translations cannot be recovered
  unambiguously for a populated field, report it as unverifiable. Exclude notes
  whose cards are all in `English::test` or its subdecks from sentence auditing.

The owner first named the English goal, then explicitly extended the goal to
Polish selections and, on 2026-12-10, sentence/example output. Identification of
selected Polish text is sufficient; identifying the original sense group for that
text is unnecessary. The Polish audit remains an exploratory comparison, while the
sentence audit compares the content produced by the current renderer. Neither
implies that every note field is covered by a compatibility audit.

For the normal Diki-backed vocabulary workflow, this is the intended identity of
the English content. The owner always wants Diki's stored English form.

The owner's conceptual model is a mapping:

```text
Diki English key → Polish translations
```

Diki can interpret a query as an entry under a different English headword. Mirror
that distinction in the workbench. This describes the owner's desired integration
model; Diki's private database implementation and internal keys are not exposed
or independently verified. The observable evidence is the relevant entry's
displayed English headword in dictionary content.

A successful lookup URL or a section title repeating the search term is not, by
itself, proof that the term is an entry headword.

### Resolution and case — accepted 2026-11-21

Preserve query casing. Prefer an exact-case genuine headword, then a unique
case-insensitive headword spelling. If no headword matches but the response has
one full dictionary entry, use its first headword. Thus `basel` → `Basel` and
`lead astray` → `lead somebody astray`. Multiple unmatched entries or ambiguous
case-only spellings require suggestion selection.

`Polish`/`polish` and `Turkey`/`turkey` have different meanings: select only the
matching entry's meanings/audio. Never merge them through lowercase comparison.
The resolved, original-cased headword flows into drafts, previews, new Anki notes,
and CLI capture. Anki matching follows resolution and validates case-distinct
identity even though standard Latin-character searches are case-insensitive.
See [ADR 0005](../decisions/0005-diki-headwords-and-case.md) for evidence, cache
compatibility, and matching rules. Existing refresh still locks the English field.

### Resolution belongs to capture or current-word processing

The owner confirms that dictionary CLI capture resolves the relevant Diki entry
before appending the English word. That input is already Diki-compatible in the
English sense. Manual/book/historical inputs can still need resolution.

The browser's per-word lookup and spelling choices supersede the old whole-list
raw/prepared preprocessing workflow, which was removed on 2026-11-19. Vet the current
word as it is processed; no separate pre-vetted full list is required by the owner.
See [vocabulary source rules](../features/vocabulary-queues.md) and completed
retirement `L-001` in [maintenance and retired workflows](../features/maintenance-and-tooling.md#whole-list-preprocessing-retired-l-001).

### Confirmed example: `causes` → `cause`

Source supplied by the owner:
[Diki query for causes](https://www.diki.pl/slownik-angielskiego?q=causes).

The owner pasted page content showing a query/section for `causes`, a main
headword `cause`, noun and verb meanings, and a separate related-phrases section.

| Concept | Value |
| --- | --- |
| Original queued text / lookup query | `causes` |
| Relevant Diki headword | `cause` |
| Intended stored Anki `en_word` | `cause` |

Do not preserve `causes` in `en_word` solely because it was queued. Likewise, do
not derive `cause` by an independent stemming assumption: the dictionary entry
provides the identity. The pasted content is a documented owner example, not a
captured raw-HTML regression fixture or a claim about a fresh HTTP response.

Source completion concerns the current original queue entry; other pending
variants remain unevaluated until their own turn. See
[vocabulary queue rules](../features/vocabulary-queues.md).

### Compatibility goal and existing notes

The owner aims to make normal Diki-backed English and Polish content compatible,
which is expected to be useful for future processing. Existing collection entries
may not all meet that goal, particularly manually created older notes.

This is a target, not evidence that every note field complies. The read-only
headword and Polish audits are recorded in the [Diki compatibility feature](../features/diki-compatibility.md).
The owner-directed one-time Polish translation reconciliation completed on
2026-12-08 for the three normal vocabulary note types; the current audit reports no
no-match translations and 12 empty fields queued for manual recreation. That
exploratory comparison does not define a versioned `pl_translation` encoding
contract. Reconciliation of other parser-produced note fields still needs
field-specific target contracts and explicit review rules.

The existing [`en_word` version 3 contract](../../note-data-contracts.md) validates
stored syntax; it does not establish dictionary membership or Diki compatibility.
The compatibility goal does not silently change that parser, its allow-list, or
its version. Headword casing is now specified above; broader stored-field
normalization/encoding questions remain separate.

### Multiple genuine headwords

If the relevant Diki entry has several genuine English headwords or alternative
spellings, the owner does not consider the choice between them important. Any
such headword is acceptable for compatibility with that entry.

Unique-entry fallback uses the entry's first genuine headword, as reconfirmed on
2026-11-22. Any of its genuine alternatives remains acceptable. A UI option to
choose between alternatives within that same entry is low priority, not a required
step. This differs from ambiguity between several full entries, where a choice is
required if none matches. Related phrases and generated collocations do not
provide alternative headwords for the relevant entry.

### Result recognition and choices — accepted 2026-11-22

Only English→Polish entries establish a result for this workflow; reverse-only
content counts as not found. Full entries take precedence over collocations.
Exact matching remains automatic; ambiguous full entries require a headword
choice. Alternatives within a single entry remain acceptable, with its first
headword used by unique-entry fallback. Related compact English entries offer
their first headword per row through a separate choice list; spelling suggestions
take precedence over that list and word-by-word fallback. Negative and
word-by-word notices do not turn supporting translations into phrase entries.
Unknown layouts are logged for later discovery. Collocation content handling is
still deferred. See [ADR 0007](../decisions/0007-diki-result-recognition.md).

### Alternative headwords and existing Anki notes — accepted 2026-11-22

The selected entry's genuine English headwords represent the same entry for
existing-note matching. Search them in Diki order, using the first valid match;
the selected spelling itself still follows the resolution rules above.
`anesthetic` therefore finds an existing `anaesthetic` note because that is the
entry's first genuine headword. Related/unselected entries and spelling similarity
are not equivalence evidence. Preserve meaningful-case safeguards for every
alternative, not just the selected spelling. Refresh retains the existing English
value and note ID. Duplicate variant notes remain a manual collection concern.
See [ADR 0008](../decisions/0008-diki-entry-alternatives-and-existing-notes.md)
for the source case, detailed matching rules, and verification.

## Human translation selection

The application presents Diki translation alternatives and the owner chooses a
diverse set they judge relevant to know. Selection is not restricted to the one
meaning that prompted the lookup.

There is intentionally no strict algorithm for what counts as representative.
The selection UI exists to support the owner's judgment. Do not turn frequency,
number of senses, or book context into mandatory automatic selection rules.

When the alternatives seem very different, [LLM assistance](../features/llm-assistance.md)
provides quick explanatory help. Its purpose is understanding the word/meanings;
the owner still chooses the useful translations.

This establishes selection authority, not every editor rule: final formatting and
edit behavior still need specification. Diki groups may remain useful for
presenting alternatives in the UI without becoming required stored provenance.

## Polish compatibility and refreshing existing notes

The current extraction produces a list of lists of translation strings, and the
owner selects some of those strings. The goal is that code could later extract
those strings from Diki HTML and compare them with stored Polish content to
determine exactly what was selected.

Older notes were manually authored. Their visible translation choices can be
reasonable while their stored wording/format is not predictably comparable with
the extractor's output. Refreshing an existing note during normal new-word
processing is therefore useful even when the owner selects the same translations:
it rewrites the content through the app's deterministic construction path.

This explains the purpose of the existing overwrite/update feature. It is not
merely a duplicate workaround or a feature for visibly changing meanings. See
[existing-note refresh](../features/existing-note-refresh.md).

### Observed construction and limits

- `FactoryService.translation_html` HTML-escapes selected string values, joins them
  with commas, and uses a selected break marker for some sense separators.
- The stored values come from editable draft `value` strings, not a check that
  each value remains equal to the original Diki text. The UI also permits custom
  translations. The owner's tentative direction for these features is below.
- Commas are also possible inside translation text; optional breaks do not provide
  an unconditional record of every original group boundary.
- A saved regression case for `flimsy` has the identical string `marny` in two
  different groups. The owner does not require distinguishing those source groups
  when recovering selected text, so this is not itself a compatibility blocker.

These observations explain the remaining design questions, not a decision to
replace the current field format or reject existing content. Plain extracted
strings are the comparison goal; HTML escaping/separators and any normalization
need explicit rules before a definitive contract-level compatibility audit can be
implemented. An exploratory best-effort comparison is recorded in the
[Diki compatibility feature](../features/diki-compatibility.md).

### Confirmed reconstruction scope

Recover which translation text values were selected. The original Diki sense
group/occurrence is not necessary, including the uncommon case of the same text
appearing in several groups. This does not request removing grouping from the UI
or decide display order, separators, or how repeated text is presented.

### Tentative direction: selection-only translations

The owner rarely used translation editing in the new UI and recognizes its
tension with Polish compatibility. They are leaning toward eventually removing
the ability to alter/add Polish translations in the normal workflow and allowing
only selection of original extracted strings.

**This is not a final decision.** The owner explicitly wants to think about it.
Keep the editing/custom-translation UI in place until the decision is settled;
do not implement its removal as part of this documentation. See
[the open roadmap decision](../roadmap.md#open-decision-selection-only-polish-translations).

The exact Polish serialization/parsing contract also remains open. Do not make
continued walkthrough progress depend on immediately settling these two matters.

Only `en_word` syntax currently has an agreed parser in the existing field-contract
document. This semantic goal does not by itself define a new `pl_translation`
parser, version, migration, or historical verification result.

## Interesting words missing from Diki

When a genuinely missing word/phrase is interesting enough to learn, the owner
adds it to a separate **Diki-missing deck in Anki**.

**The only defining criterion is that the word/phrase does not exist in Diki.**
Its content may be a substitution, paraphrase, translation, or another format;
format does not broaden or change the deck's definition.

That provides an intentional path for vocabulary without a suitable Diki entry;
do not force such content to pretend to be Diki-compatible. Live Anki inspection
on 2026-11-17 established the deck as `English::Diki_missing`, containing 36 notes,
all of type `Basic dikiMiss [+image]`. Its fields are `en_word`, `pl_translation`,
and `image`. See [the Anki structure snapshot](anki.md#diki-missing-deck) for the
observed structure.

The owner describes the existing deck as a mixture of past plans/ideas and content
they could not find in Diki. Do not derive a uniform missing-note field contract
from those historical examples. Further questions about its images, substitutions,
or formatting are parked so the walkthrough can cover the main project workflow.

A temporary HTTP/lookup failure does not by itself demonstrate a genuinely missing
entry. Existing field-contract documentation excludes the missing note type from
its audit scope; that scope is unchanged by this inventory.

## Pronunciation audio

The owner's requirement is a suitable pronunciation recording for the relevant
English word. **British and American recordings are equally acceptable.**

British-first arose from the original implementation: the owner manually inspected
some pages, found British recordings commonly available, and used American audio
as a fallback. It was not a deliberate dialect preference or a hard product rule.

The current `external_apis/diki_audio.py` selector can retain its ordering: exact
spelling, then space-only variants, with British before American within each tier.
That is observed fallback behavior, not an acceptance criterion requiring British
speech. No chooser, dialect setting, or change to selection order was requested.
Audio remains an enrichment to the core English/Polish note content.

## Verb forms

Owner-approved 2026-11-29. Extract Diki's advertised `.vf` blocks for the selected
verb meanings, retaining entry/meaning/part-of-speech identity. All Diki form blocks
qualify, including regular spelling adjustments. A noun section does not inherit a
preceding verb's forms. Preserve original headword identity and the selected Polish
content separately from verb-form HTML.

The generated `verb_forms` field uses `past tense:` and `past participle:` labels
with the `verb-form-label` class.
The card template places English first, its main audio next, and the form block
underneath, inside the same word container. The form block is 70% of the English
font size; tense labels are bold green (`#228b22`).
The complete form block, including all form audio controls, is initially collapsed
inside `<details class="verb-forms-hint">` with a **past forms** summary. Clicking
reveals its full contents; each newly rendered card side starts closed again.
The main word and its normal Anki audio remain outside that collapsed section.
Unqualified forms belong to both dialect lists. Keep a compact two-line block only
when each available tense has one spelling shared by both dialects. Repeated
metadata for the same spelling and missing audio do not change that decision.

If either tense has multiple spellings or different British/American spelling sets,
render the whole field as a three-row table: `Dialect | Br | Amer`, past tense, and
past participle. Both tenses use the grid, even when only one is complicated. Each
alternative occupies its own line in its dialect cell, with its audio alongside.
Shared alternatives appear explicitly in both columns, including identical columns
for cases such as `gnawed/gnawn`. Subtle borders divide the cells. Unavailable cells
stay empty; compact output omits unavailable tense rows. No known forms means an
empty field. Dictionary text is HTML-escaped in both layouts.

Each displayed form has at most one available local sound reference, selected
British-first with American fallback. Spelling dialect and recording accent are
independent: use the advertised recording even if its accent differs from the
form's dialect label. Do not guess recording filenames or infer audio availability
from phonetic imagery. Missing audio does not remove known form text.
Form recordings use explicit click-to-play buttons beside local
`<audio preload="none" src="verb-….mp3">` elements, not Anki `[sound:…]` tags:
ordinary hint fields do not suppress hidden audio's automatic playback. Neither
rendering the card nor opening the section starts a form recording. Media references
stay in the note field so Anki can discover and synchronize the local files.

Source metadata is carried during curation and verified against retained HTML at
preview/save. This is additional provenance for conjugation choice, not a new
requirement to recover original group identity from stored Polish translations.
Do not infer a confirmed meaning from arbitrary edited/custom wording. Conflicting
selected conjugations and unresolved provenance are shown/logged for later owner
decisions rather than silently merged. See [implemented behavior](../features/verb-forms.md).

## Example sentences

Diki examples remain attached to their meaning rows. For each selected Polish
translation row, store at most the first attached bilingual example in the Anki
`sentences` field. If the example has no Polish text, retain its English sentence
without inventing a translation. A selected row without examples contributes
nothing; when no selected row contributes an example, leave `sentences` empty so
Anki's `hint:sentences` filter has no reveal to show.

The approved appearance, trialled on `take` in `English::test`, is a collapsed
sentence hint containing one block per represented row. In Anki's light mode use
dark green (`#28613b`) for Polish labels, dark blue (`#234d84`) for English
examples, and the card's text color for Polish examples. In night mode keep soft
green (`#a9c9ad`), soft blue (`#a9bfe0`), and white (`#ffffff`). The note type's
CSS selects the palette for the current Anki client. Preserve source
capitalization and escape source strings before adding markup. The sentence block
uses `66.666%` font size. The card template's `hint:sentences` controls the reveal;
do not add an inner toggle. If there are no sentences, there is no reveal.

For bolding, try the saved English word first, then the selected Diki entry's
alternative headwords in dictionary order. For each candidate, recognize its exact
whole-word spelling first, followed by common regular English plural/third-person,
`-ing`, and `-ed` spelling forms (including consonant doubling and final `e`/`y`
rules). For recognized phrases, inflect only the lexical head at the beginning
and keep the remaining phrase anchored: `close in` can match `closing in`, and
`nugget of wisdom` can match `nuggets of wisdom`, not `nugget of wisdoms`.
Diki's `sb`/`sth`/`somebody`/`something` placeholders are object slots and may be
omitted or realized by a short object phrase, while the other phrase words remain
anchored. Do not infer irregular forms, synonyms, or other paraphrases. Preserve
case-sensitive Diki headword distinctions. If the Polish translation occurs in
multiple Diki rows and the historical note cannot identify its source row, use
the first matching row in parser order; this is the owner's selected fallback.

The original live note, note ID `1796853294667`, is the visual test fixture in
`English::test`. Its two examples demonstrate the green translation labels, blue
English examples with bold `Take`/`take`, themed Polish examples, and approved size.
This live note is not a permanent test fixture in the code repository.

Existing notes require careful reconstruction: saved Polish values may repeat in
different Diki rows, be custom/edited, or have lost row separators. Automatic
population must use retained HTML only, apply the first-row fallback above, and
report remaining edge cases before any collection write. The read-only
[sentence coverage audit](../features/example-sentences.md) estimates what can be
reconstructed; it does not update Anki.

## Cached source material and compatibility checks

### Direct vocabulary images — authorized 2026-11-28

For the optional new-note image picker, discover only advertised direct JPEG
vocabulary images under `/images-common/words/` in the resolved English entry's
`a.dictpict > img.pict` gallery. Preserve entry/headword/case selection; other
entries, phonetic graphics, CDN thumbnails, and picture-detail pages are not
image candidates in this version. The image bytes are separate resources and
are prepared/cacheable on the Mac without refreshing retained HTML. An absent
or failed image does not mean the dictionary entry is absent.

Meaning-ID labels, picture-detail pages, and additional thumbnail sources remain
pending exploration. Discovery does not change the translation representation
or the currently agreed stored-field audit scope. See
[optional image authoring](../features/image-authoring.md).

### Retained HTML snapshot

The owner wants Diki HTML to be retained and reused for two purposes: offline
processing of pending vocabulary, and repeated compatibility/contract/refinement
work on words already in Anki. A repeated check should not require downloading
the same HTML again merely because it is a new run.

Raw HTML is reusable source input, separate from extracted strings and stored
Anki values. The owner accepts an accumulated **rolling snapshot**, downloaded
across weeks, as the comparison reference. Diki compatibility refers to that saved
source; routine expiry or refreshing already available content is not required.

The owner will manually evaluate assertion/test failures when wording or HTML
changes may be responsible. Do not silently refresh source or alter expected
results/notes to force compatibility. See
[ADR 0003](../decisions/0003-rolling-diki-snapshot.md).

See [cache and background preparation](../features/offline-cache.md) for the two
confirmed goals, observed mechanics, and existing-note coverage gap.

## Implementation evidence and gaps

- [`external_apis/diki_api.py`](../../external_apis/diki_api.py), `lookup`, now returns
  a resolved headword, meanings, suggestions, and case-distinct matching metadata.
  Shared entry selection is in `external_apis/diki_entries.py`. The lower-level
  pure `parse_meanings` helper retains exact-headword extraction; browser/CLI lookup
  and `get_meanings` add unique-entry resolution and canonical-link page selection.
- Lookup checks retained HTML's recorded URL provenance and parses a resolved or
  explicitly chosen alternate headword from the URL linked by that headword in the
  selected entry. A failed/missing canonical link is surfaced rather than falling
  back to alias HTML. See
  [ADR 0012](../decisions/0012-canonical-headword-html.md).
- [`backend/services.py`](../../backend/services.py), `lookup_current`, resolves
  Diki first, then checks Anki. Drafts distinguish original `sourceWord` from
  `resolvedWord`; preview and save preserve the resolved spelling. Legacy drafts
  without that identity are looked up again by the browser on reopening.
- Q-001 now identifies and consumes the original current source occurrence,
  independently of the selected lookup/saved spelling. Saving `cause` can therefore
  consume original `causes` without removing another queued `cause`. This fixes
  source bookkeeping; the later ADR 0005 change also implements headword-first matching.
- A generic custom-card path exists, but no reviewed rule guarantees routing
  genuinely missing words to the owner's specific missing deck and note type.
- Deterministic serialization of current draft values exists, but does not alone
  prove that saved translations match Diki strings or are recoverable as selected
  values. Original source-group identity is not required. The compatibility goal
  and its remaining decisions are above.

## Authority

These intended rules come from the owner's fourth through nineteenth interview batches
on 2026-11-17. Batch 6 fixes the missing-entry definition and parks historical
exception details. Batch 8 extends compatibility to Polish selections and explains
existing-note refresh. Batch 9 removes the need for source-group identity and
records selection-only editing as tentative. Batch 12 establishes cache reuse for
both pending and existing vocabulary. Batch 13 accepts rolling-snapshot retention
and manual evaluation of source-change failures. Batch 14 clarifies dialect-neutral
pronunciation and CLI examples, with note sentences deferred. Batch 19 confirms
CLI-compatible English capture and deprecates whole-list preparation. Missing-note
observations come from read-only live Anki queries.
See the [walkthrough checkpoint](../review.md) for answers and unresolved questions.
