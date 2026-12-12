# ADR 0013: Trial picture layout on Anki notes

Date: 2026-12-12. Status: trial approved; the owner will revisit after using it.

## Decision

Use the same image-field renderer for new-note authoring and the existing-note
picture migration. Center one picture. Place pairs side by side, in reading
order. Center any unpaired last picture on its own row. That yields a pair plus
one centered picture for three images, and a 2×2 grid for four.

For migration and new-note authoring, a Diki entry bundle qualifies if it
contains at least one of the note's saved or currently selected Polish
translations. A translation repeated in another bundle does not invalidate
either match. For migration, include all verified cached pictures from qualifying
bundles in source order. If no qualifying bundle has a cached picture, the note
is not a migration candidate.

New-note authoring keeps its existing optional single-image picker. A selected
picture uses the centered one-image case of the same renderer. The picker offers
only Diki pictures from qualifying bundles. If a translation change makes the
selected Diki picture ineligible, replace or remove it before saving. External
image search and selection do not use Diki bundle matching.

This layout and the choice to group multiple matching pictures are provisional.
There is no scheduled review or automatic rewrite of previously saved notes.
