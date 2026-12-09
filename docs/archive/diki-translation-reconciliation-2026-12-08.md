# Diki Polish translation reconciliation — completion record

Completed: 2026-12-08. Profile: `User 1`.

## Scope and result

The one-time reconciliation covered the 133 normal vocabulary notes classified as
`no_match` by the read-only Polish compatibility audit. The final audit checked
2,290 notes across the three normal vocabulary note types and found **2,278 complete
matches, no no-match notes, and 12 empty Polish fields**. The 12 empty fields were
left in place and added by the owner to `words_to_add` for future manual recreation.

Of the initial 133 no-match notes, 124 `pl_translation` fields were updated through
the guarded one-note script and verified by read-back; 9 were already identical to
their selected exact parser strings. No fields were cleared, no other note fields
were changed, and no notes were deleted.

## Reconciliation rules used

Agents could use clear meaning-equivalence to associate stored text with a Diki
translation, including clear shortened forms, explanatory expansions, and obvious
word-order or presentation variants. Saved values were still exact strings from the
current parser, in parser order. When one short translation clearly fit multiple
very close Diki entries, the first parser-order entry was selected. Uncertain
mappings were left unchanged unless the owner later approved a specific choice;
for `eager for something`, the owner authorized selecting both parsed strings.

Each note was prepared separately from retained Diki HTML. Every applied update used
the guarded one-note command, which validates profile/type/current fields, changes
only `pl_translation`, and verifies read-back. No Diki pages were fetched.

## Archived implementation snapshot

The one-time implementation and its original detailed feature history are preserved
in the sibling data repository:

[`archives/diki-translation-reconciliation-20261208T213833Z.tar.gz`](../../../Anki-Flashcards-Factory-data/archives/diki-translation-reconciliation-20261208T213833Z.tar.gz)

The archive contains the reconciler, agent instructions, reconciliation tests, the
detailed pre-summary feature history, this completion record, and a SHA-256 member
manifest. The independent read-only compatibility audit remains active in `tools/`
with its tests and usage documented in the maintained Diki compatibility feature.
