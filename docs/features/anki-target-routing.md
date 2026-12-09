# Default Anki routing and one-card overrides

Implemented 2026-11-29 after the owner-approved deck consolidation and routing
design. The [Anki contract](../contracts/anki.md#default-routing-for-new-notes)
owns the routing precedence and existing-note preservation rules.

## Home-screen settings

**Default routing** on the home screen opens an editable dialog in the same tab.
It contains five global note-type destinations and per-source overrides for each
type. Deck dropdowns use live Anki deck names. **Save routing** persists changes;
Close/Escape cancels unsaved edits. **Refresh decks and settings** reloads both,
so refresh also discards unsaved edits. The dialog supports narrow screens and
native keyboard focus containment.

The first successful routing read for an Anki profile seeds these names by their
existing Anki deck IDs:

| Note type | Initial global destination |
| --- | --- |
| `Basic [reverse+audio]` | `English::8#` |
| `Basic [reverse+audio+image]` | `English::6#-wiht-picture` |
| `TEMP Image recall` | `English::5#-image-recall` |
| `Basic dikiMiss [+image]` | `English::Diki_missing` |
| `Basic [reverse+audio+verb_forms]` | `English::9#-verb-forms` |

These names are bootstrap defaults, not ongoing hardcoded routing. Settings are
editable and scoped to the active Anki profile. No deck is created by routing.
If an initial deck is missing, the editor identifies it as missing and the owner
must explicitly select a valid destination; later appearance of a matching name
does not silently bind it.

## Per-source rules and inheritance

Every discovered vocabulary source has a row for each of the five note types.
**Use global default** means there is no source override for that type. Source
identity is its exact relative path under the configured words directory, the
same identity used by the source workspace.

For example, the main source can inherit normal vocabulary → `8#`. Once the owner
creates a Fablehaven deck in Anki, refresh settings and select it only for that
source's `Basic [reverse+audio]` row. Leave its picture row inherited: pictures
then go to the global `6#-wiht-picture` deck. No future book deck is pre-created or
guessed. Until a source override is saved, that source inherits global defaults.

New source workspaces start with the normal vocabulary model and its established
English/Polish/audio mapping. Existing model settings, unfinished drafts, and
one-card overrides are preserved. The older saved queue `deck_name` no longer
controls new-note placement; there is no second fixed per-queue destination.
Note-type/field configuration remains available when a workspace needs it.

## Effective target and overrides

The backend first determines the effective note type. Selected original verb
meanings with Diki form blocks use `Basic [reverse+audio+verb_forms]`, which also
supports optional pictures. Otherwise selecting a prepared picture switches a new
note to `Basic [reverse+audio+image]`; removing it restores the ordinary effective
type. Explicit model overrides remain available. The destination is then resolved as:

1. Explicit one-card deck override.
2. Source-specific rule for that note type.
3. Global rule for that note type.

**Override destination** remains available before or after a successful preview,
including when a default destination is missing. A deck-only override retains the
current model/mapping; choosing a different model loads its fields. It does not
change source/global settings. **Use automatic routing** removes the one-card
override. Selecting a picture retains an explicit deck override while using the
picture model. Changing/removing an override safely ignores late lookup responses.

The workspace banner and server preview show the effective destination and whether
it came from a global default, source rule, or one-card override. Destination
resolution is server-owned; the browser requests the resolved target rather than
maintaining a separate routing-precedence implementation.

**Create custom card** initially selects `Basic dikiMiss [+image]` and resolves its
destination (initially `English::Diki_missing`). The current queue word still
prefills the English field. Choosing another type resolves that type's route;
choosing an explicit deck overrides routing for that custom card only. All schema
fields remain editable. The image-recall rule does not introduce a new image-recall
authoring workflow.

## Rename/deletion, preview, and recovery

- Configured destinations store Anki deck IDs and a last-known name, under the
  profile that supplied them. Resolve the current name before saving: renaming a
  deck keeps its route valid; deleting it does not bind a replacement with the
  same name. ID-based one-card overrides also carry their profile. Older name-only
  draft overrides are accepted only when that name currently exists.
- The selected destination is rechecked immediately before `addNote`. Missing or
  changed destinations produce an explicit error; no silent fallback or deck
  creation is attempted.
- Preview/resolve returns a target token. The UI submits that token on creation;
  if the effective destination changed, refresh the preview before saving. Settings
  also have revision checks to prevent an older dialog overwriting a newer save.
- An already-started save retains its journaled target and complete intent. Routing
  changes cannot redirect a retry or authorize a second note. Different content or
  a switch between ordinary/custom actions is rejected while an earlier submission
  is unresolved. A pre-submission preparation failure can be corrected safely.
- Read-back verifies the destination by deck identity for new saves and
  existing-note updates, including recovery after a rename. Existing-note updates
  validate all card IDs, move all cards belonging to the note together, and verify
  the resolved/overridden target deck.
- Accepted-save queue-removal retries remain local-only, including when Anki is
  unavailable. Routing is not a prerequisite for completing such a removal.

## Storage and code map

Settings live in `deck_routing` in the existing
`ANKI_FACTORY_DATA_DIR/anki_flashcards_factory.sqlite3`, keyed by Anki profile.
Each row contains a revision, global model→deck references, and source/model
overrides. `word_saves.intent_json` records the submitted intent for recovery;
completed historical expected payloads are not rewritten. No new environment
variables or independently located configuration files were introduced.

| Responsibility | Main code |
| --- | --- |
| Profile/deck catalog, bootstrap defaults, settings validation/persistence, route precedence, and tokens | `backend/routing.py`: `DeckRouting` |
| Settings editor, live dropdowns, source inheritance, and revision-aware save | `frontend/src/RoutingSettings.tsx`, `RoutingSettings.css` |
| Settings and route-resolution endpoints | `backend/app.py`, `backend/schemas.py`: `/backend/routing`, `/backend/routing/resolve` |
| Effective model/field selection and authoritative creation target | `backend/services.py`: `_card_target`, `_creation_target`, `resolve_routing` |
| Ordinary preview/create, custom create, and existing-note deck preservation | `backend/services.py`: `preview_current`, `commit_current`, `create_custom_card`, `_commit_and_verify` |
| Workspace model/draft persistence and source discovery | `backend/storage.py`: `SessionStore` |
| Picture transitions, route display, one-card override, and custom-card initialization | `frontend/src/App.tsx`: `Workspace`, `CustomCardForm` |
| Frozen save intent, interrupted-save recovery, and destination read-back | `backend/word_completion.py`: `prepare`, `inflight_for_entry`, `recover`, `compare` |
| Live deck tree/model counts and review scoping | `backend/services.py`: `decks`, `deck_tree`, `deck_context`, `_deck_query`, `review_snapshot` |
| AnkiConnect request transport, addNote, and live card/model reads | `external_apis/anki_connect.py` |

Coverage export and image-benchmark sampling select by note type, not by deck;
the consolidation did not require changing their scopes.

## Obsolete-name investigation

The explicit read-only audit before this implementation found no hardcoded old
deck names in runtime code, deployment configuration, CLI tools, or shared editor
settings. The active main workspace still stored deleted `English::D1`; three
unused legacy review rows did too. Fablehaven had no saved target. No saved
one-card override referenced a deleted deck.

Completed save records retained D1/A1 as historical destinations (19 D1, one A1
at the audit). No pending/submitted saves or unfinished source removals were found.
The new resolver replaces the obsolete queue-target behavior without rewriting
those historical records or discarding drafts. Fake test collections and historical
documentation may still use the old names; they do not select real destinations.

## Verification

Offline regressions exercise global/source/one-card precedence, picture transitions,
custom defaults, source consumption, missing/deleted/renamed decks, profile changes,
revision conflicts, stale preview rejection, in-place update preservation, and
interrupted ordinary/custom saves after routing changes. All stores and Anki
responses are controlled fixtures.

Full verification passed with `python -m tools.check`: Ruff lint/format (85 Python
files), Pyright with zero errors/warnings, 370 tests (364 passed, six opt-in checks
skipped), and the frontend TypeScript/Vite production build. The routing suite adds
21 regressions. New SQLite statements are parameterized, deck/source identities are
validated, and target tokens use SHA-256 for consistency checking; no credentials
are part of routing settings or tokens.

An isolated headless-Chrome check of the built UI verified settings save/reopen,
source-specific normal routing with inherited picture routing, picture removal,
custom missing-Diki defaults, shortcut isolation, narrow-screen dialog/Escape,
one-card overrides with delayed deck lookup, and submitted routing tokens. All
HTTP was intercepted; no real Anki/Diki/provider request or collection change was
used for implementation verification.
