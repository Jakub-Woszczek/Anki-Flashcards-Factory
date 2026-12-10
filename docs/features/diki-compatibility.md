# Diki compatibility audits and historical translation reconciliation

Last updated: 2026-12-08.

## Compatibility goal and scope

Diki compatibility is relative to the current parser: for an in-scope note, parsing
its retained Diki HTML should reproduce the corresponding saved content. The active
compatibility audits cover the three normal vocabulary note types:

- `Basic [reverse+audio]`
- `Basic [reverse+audio+image]`
- `Basic [reverse+audio+verb_forms]`

Diki-missing and image-recall note types are outside this scope. Retained HTML is the
source for audits; these commands do not fetch Diki pages or write to Anki.

## Active read-only audits

The English-headword audit is:

```bash
python -m tools.audit_diki_headwords
```

It checks exact agreement between each stored `en_word` and the current parser's
resolved headword, including meaningful case. The latest full run checked 2,290
notes and found exact matches for all 2,290.

The Polish-translation audit is:

```bash
python -m tools.audit_polish_compatibility --sample-size 0
```

This compares saved `pl_translation` text with translations extracted by the current
parser. It is an exploratory, best-effort comparison, not a complete serialization
contract: selected sense-group identity is not required, and commas/breaks can make
some fields ambiguous. `--sample-size 0` reports corpus totals without note examples.

The latest full run checked 2,290 notes and reported:

| Result | Notes |
|---|---:|
| Complete matches | 2,278 (99.5%) |
| No exact match | 0 |
| Empty Polish field | 12 (0.5%) |

The owner left the 12 empty fields unchanged and added their English words to the
vocabulary queue for future manual recreation.

The sentence/example audit is documented separately in
[Example sentences in Anki notes](example-sentences.md). It regenerates the
sentence field with the current renderer and checks populated Anki fields for an
equivalent match in text, row structure, and bold emphasis. Empty fields count
toward coverage only. Test-deck-only notes are excluded, and unavailable or
ambiguous inputs for a populated field are classified as unverifiable.

## Completed one-time Polish reconciliation

On 2026-12-08, the 133-note no-match bucket was reviewed using retained HTML and
guarded, one-note updates. Clear meaning-equivalent matches were accepted, but saved
values remained exact strings from the current Diki parser. Of the 133 notes, 124
fields were updated and read-back verified; 9 were already identical to their
selected parser strings. The final audit found no remaining no-match notes. Only
`pl_translation` was changed; no notes were deleted.

The detailed completion record is in
[`docs/archive/diki-translation-reconciliation-2026-12-08.md`](../archive/diki-translation-reconciliation-2026-12-08.md).
The one-time reconciler, its instructions and tests, and the previous detailed
feature history are preserved in
[`archives/diki-translation-reconciliation-20261208T213833Z.tar.gz`](../../../Anki-Flashcards-Factory-data/archives/diki-translation-reconciliation-20261208T213833Z.tar.gz)
with SHA-256 manifests.

## Remaining limits

These Polish results describe the current parser and this one-time reconciliation;
they do not establish a versioned `pl_translation` field contract. Sentence/example
compatibility has a separate rendered-content check. Audio, image, and
verb-form compatibility remain unaudited dimensions. See the
[Diki contract](../contracts/diki.md) and
[development audit guidance](../development.md#explicit-integration-checks-and-collection-audits).
