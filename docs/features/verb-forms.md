# Meaning-linked Diki verb forms

Implemented 2026-11-29. The [Diki contract](../contracts/diki.md#verb-forms)
owns the content/rendering rules. The
[one-time existing-note migration](#existing-note-migration--2026-12-10) is complete.

## Authoring and Anki presentation

Selecting an original Diki verb translation with a form block automatically uses
`Basic [reverse+audio+verb_forms]`, initially routed to `English::9#-verb-forms`.
This includes all Diki form blocks, not just a linguistic irregular-verb list:
`grip → gripped` is eligible too. A noun-only selection stays ordinary vocabulary.
Explicit one-card model/deck choices and source/global routing retain their roles.

The new model extends the ordinary vocabulary fields with `verb_forms` and optional
`image`. It retains the usual two card directions, styling, and sentence hint.
Whenever a template displays `en_word`, it is followed by the main `audio_en`
recording and then the conditional `verb_forms` block, all inside the word container.
The forms use 70% of the English word's inherited font size. Their `past tense:` and
`past participle:` labels are bold green (`#228b22`), using the
`verb-form-label` class in the generated field. The English-front answer inherits that block through
`FrontSide`. Pictures appear with Polish content; choosing one retains the verb
model/destination instead of switching to the ordinary picture type.

Anki and browser preview initially show a **past forms** reveal label underneath
the main pronunciation. The complete form text, grid, and all form audio controls
are inside a closed HTML `<details>` section. Opening it reveals the smaller,
green-labelled forms; each newly rendered card side starts closed again.

Each available form recording has an explicit play button and a local
`<audio preload="none" src="verb-….mp3">` reference stored in the note field.
Only the main pronunciation uses Anki's automatic `[sound:…]` playback. Showing the
card or revealing forms does not start any form recording. Browser preview remaps
the generated filenames to its validated local audio endpoint and resets the
section when changing words. Missing recordings leave the form text intact. Missing
tense categories are omitted in compact output or left empty in a grid; an unavailable
form block produces an empty field.

### Compact versus grid boundary

The renderer chooses one layout for the whole field. One shared spelling per
available tense stays compact (`stride → strode / stridden`, `seek → sought / sought`).
Any extra alternative or British/American difference switches both tenses to a
bordered three-row grid with `Dialect | Br | Amer` headers. Each alternative is on
its own line with an optional recording; missing audio alone never triggers a grid.
Repeated source labels for the same spelling are deduplicated before choosing.

For `shrink`, the field is:

| Dialect | Br | Amer |
| --- | --- | --- |
| **past tense** | shrank<br>shrunk | shrank<br>shrunk |
| **past participle** | shrunk | shrunk<br>shrunken |

The smallest shared-alternative boundary is `gnaw`: adding `gnawn` to the otherwise
single `gnawed` participle triggers a full grid with identical dialect columns.
Conversely `initialled` (Br) versus `initialed` (Amer) triggers a grid even with only
one spelling in each cell. An unavailable tense still has its empty grid row.
The grid inherits the field's existing 70% font size and bold green tense labels;
Anki and browser preview use the same scoped cell borders and alternative layout.

### Collapsed past forms and manual pronunciation

On 2026-11-29, the owner approved the trial on the existing `shrink` example in
`English::test` and made it the default for normal authoring. The shared renderer
wraps compact and grid output in the same closed section; no known forms means no
section or reveal label. Both preview and save use the same manual-player markup.
Only generated `verb-<64 lowercase hexadecimal characters>.mp3` filenames are
accepted, never arbitrary URLs or paths.

Explicit local audio elements avoid Anki's autoplay queue: the
[standard hint filter](https://docs.ankiweb.net/templates/fields.html#hint-fields)
hides visuals but does not suppress `[sound:…]` autoplay. Anki recognizes local
audio-element `src` references as note media. Revealing the section itself does not
play its recordings. The main word retains its normal audio behavior. Setup adds
the scoped reveal/player CSS to an existing matching verb model on `--apply`,
preserving its existing styling and rejecting conflicting templates as before.

Trial read-back verified both card identities/decks/review state, all other fields, the
shared model, and the original three form-recording hashes. Rendered English sides
contain only the main-word Anki playback tag and a closed section holding the full
grid and seven manual recording buttons. An isolated headless-browser check of the
actual rendered HTML verified initial invisibility, click-to-reveal/collapse, reset
on new sides, 14px form text (70% of 20px), and buttons invoking the intended audio
element without playback on reveal. Player invocation was checked with a browser
playback spy; no cards were graded during verification.

After approval, the test note was regenerated through the normal renderer and its
prototype-only markup was removed. The active verb model received the managed
reveal/player styles. Actual rendered English sides again passed the isolated
browser check for closed/open/reset behavior, correct player invocation, and 70%
font sizing. Anki read-back confirmed that only main-word audio remains in its
automatic playback markup and that the form recording hashes/card state were
retained. Saved verb-model notes acquire the field markup when authored or refreshed.

Existing verb-model notes can be refreshed in place; the model is recognized at
lookup, and the [normal refresh rules](existing-note-refresh.md) apply. Routine
authoring and refresh do not convert an ordinary note to the verb model.

## Meaning identity and unresolved selections

`Meaning.source` retains an entry identity, meaning identity, part of speech,
associated forms, and diagnostic categories. Form blocks apply to their verb
section, not a later noun section in the same entry. Translation draft items carry
that provenance through selection/editing/resume. Preserving lookup can restore an
old draft's source links by exact original translation text without resetting edits.

Preview/save reparse integrity-checked local HTML and verify selected original
strings against its meanings; client-supplied form text/URLs do not become Anki
content. Edited/custom translations without a confirmed meaning, ambiguous old
strings, and selections spanning conflicting conjugation sets are reported/logged.
Conflicting sets are not silently merged; their forms are left unfilled for the
owner's later policy decision. Other confirmed information can still be saved.

## Existing-note migration — 2026-12-10

The one-time migration converted **25** older ordinary vocabulary notes and
moved their **50 existing cards** to `English::9#-verb-forms` in the `User 1`
profile. The source decks were `English::8#` (15 notes), `English::3#` (6),
`English::1#` (2), and `English::7#` (2).

Eligibility required a unique conjugation for the saved Polish selections from
integrity-checked retained Diki HTML. Seven ordinary notes with form blocks on
their headword taught different senses and were skipped. The eligible picture
notes `swell` and `wring` kept their one-card type; the separate `shrink` test note
already used the destination type. No Diki downloads were needed. All 25 notes
received form text; six received play buttons for 11 distinct cached recordings.

Anki's native conversion mapped the two card templates one-to-one. The operation
was rehearsed on a backup copy, then applied through the installed AnkiConnect
conversion API, followed by a `verb_forms` field update and a move of the original
card IDs. Live read-back verified all 50 rendered cards, preserved the original
fields, tags, note/card IDs, flags and scheduling values, and found all 392 review
entries for those cards unchanged. No unrelated note or card changed. Collection
totals remained 2,380 notes and 4,294 cards.

The pre-migration collection/media backup, checksums, and migration receipt are
in `~/Library/Application Support/Anki migration backups/verb-forms-20261210T185735Z/`.
The migration did not initiate AnkiWeb sync.

## Independent recordings and remote preparation

Headword audio keeps its existing cache/discovery behavior. Each form recording
goal uses the reserved `@verb-audio:<sha256>` cache namespace, identified by its
ordered advertised URL alternatives. Files stay in `diki_cache/audio/`; metadata,
negative discovery results, retry state, and accepted-goal receipts remain in the
existing cache index. Available cached recordings with the same source URL can be
reused, including headword recordings. Equal tense-row recording plans share media.

For both source tiers (since 2026-12-01), the remote coordinator also submits
missing form-recording plans derived from already cached HTML, inheriting buffer
or lowest source-backlog priority. Existing-note coverage remains HTML-only. It sends bounded
URLs, query/form identity, HTML digest, and discovery version, never cached HTML.
The worker tries British before American, under existing budgets/pacing/retries.
This is a separate audio-only job, not an HTML lookup for an inflected spelling.

The protocol-2 audio plan gains optional `verbForm` context; the worker advertises
`verbFormsVersion: 1`. Mac import requires the original local HTML and checks that
the form and URL plan are actually advertised there. Negative receipts, staged
files, read-back before ACK, frozen manifests, lost-ACK replay, and server cleanup
use the established transfer machinery. Earlier workers report a form-preparation
error while ordinary buffers and existing-note HTML coverage can continue.

The updated worker must be redeployed to prepare new form recordings. No live Diki
download or remote deployment is part of offline implementation verification.
Anki saving uses available local form audio; it does not wait for remote downloads.
Newly imported HTML triggers reconciliation; media finishing after the finite
startup snapshot arrives on a later launch. See [full-source preparation](remote-downloads.md#full-source-preparation--2026-12-01).
Saved form media is hash-verified through AnkiConnect. Save intent retains the
text/forms independently of changing local audio availability, so retries verify
the original submitted payload instead of creating another note.

## Edge cases and diagnostics

`python -m tools.verb_forms_report` is a read-only local HTML report: it shows each
unique source form set, generated text, query/file reference, and diagnostic
categories. It neither refreshes source HTML nor queries Anki.

Runtime diagnostics are deduplicated by source digest/query/meaning identities and
issue set, in data-root `logs/diki-verb-forms.jsonl`. A receipt table in the existing
cache index prevents repeated previews/restarts from flooding the log. Events
retain structural identifiers/issues, not raw HTML or credentials.

Read-only local inspection during implementation found 2,540 HTML files, 69 form
blocks, and 49 unique form sets. These are a rolling-snapshot observation, not fixed
expectations. Four unique sets lacked at least one advertised recording; three had
form-dialect/recording-accent differences. Examples:

| Case | Source-derived behavior |
| --- | --- |
| `weave` | `pleść/tkać` uses `wove/woven`; `lawirować` uses `weaved/weaved`, without advertised audio |
| `shrink` | Full grid: past tense `shrank/shrunk` in both columns; participle `shrunk` (Br), `shrunk/shrunken` (Amer) |
| `spring` | Full grid: past tense `sprang` (Br), `sprang/sprung` (Amer); participle `sprung` in both |
| `gnaw` | `gnawed` / `gnawed/gnawn`; transcription imagery does not imply an MP3 |
| `dive` | AmE form `dove` has only a British-labelled recording in this snapshot |
| `initial` | BrE spelling `initialled` has only an American-labelled recording |

## Setup and code map

```bash
python -m tools.verb_forms_setup          # Inspect the proposed model/deck setup
python -m tools.verb_forms_setup --apply  # Create the approved type/deck and bind its default
python -m tools.verb_forms_report         # Read-only retained-HTML edge cases
```

Setup copies the current ordinary model's two templates and styling, inserts the
conditional form block and optional picture block, then verifies fields/templates.
It is idempotent, rejects conflicting pre-existing templates, and never migrates
notes. Routing upgrades add only missing note-type destinations, retaining existing
global/source choices; deliberate setup can bind a previously missing new deck.

| Responsibility | Code |
| --- | --- |
| Parsing, provenance, selected form sets, rendering, audio plans | `external_apis/diki_verb_forms.py`, `diki_api.py` |
| Verified selection and deduplicated diagnostics | `backend/verb_forms.py` |
| Effective target, preview, save, media verification | `backend/services.py`, `word_completion.py` |
| Audio cache and transfer | `external_apis/diki_resources.py`, `diki_remote.py`, `diki_transfer.py`, `deploy/northflank/` |
| Buffers and additive routing | `backend/remote_preparation.py`, `routing.py` |
| Selection, display, local playback | `frontend/src/verbForms.ts`, `VerbFormsPreview.tsx`, `App.tsx` |

Offline regressions cover meaning/noun separation, alternatives/dialects, escaping,
missing/invalid recordings, provenance tampering, old drafts, image/type routing,
ordinary/verb refresh, additive settings, setup idempotency, media mismatch/retry,
remote fallback/reuse/negative receipts, stale HTML, lost ACK, and older workers.

## Verification and local setup — 2026-11-29

`python -m tools.check` passed Ruff lint/format (90 Python files), Pyright with no
errors/warnings, 394 guarded tests (388 passed, six opt-in checks skipped), and the
frontend TypeScript/Vite production build. The initial feature added 24 offline regressions.

The approved setup was then applied to the active local Anki profile. The new model
and `English::9#-verb-forms` deck were created, fields/templates read back, and the
new global route resolved to that deck's identity. A subsequent setup report found
both resources already present with matching definitions. Setup did not convert,
move, or create vocabulary notes. No remote worker deployment was performed;
redeploy the updated worker to enable scheduled form-audio downloads.

The owner's presentation refinement was applied to the generator and live model:
English word → main sound → forms, with 70%-sized forms and bold green tense labels.
The `shrink` example in `English::test` was updated to the styled label markup while
retaining all its audio references and both card identities. Both rendered English
sections were read back and verified to contain the main audio before the forms.

The subsequent grid refinement passed the full check with 398 guarded tests
(392 passed, six skipped), Ruff, Pyright, and the frontend build. Four additional
regressions cover the shared-extra-alternative boundary, one-per-cell dialect
differences, duplicate metadata/missing-audio compactness, and escaped alternatives
with correctly attached recordings. Existing complex/partial-tense regressions now
verify the full three-row grid. The live `shrink` example and model CSS were updated;
both rendered English sections contain the grid, its original audio set and card
identities are retained, and the Polish-only question does not expose the answer grid.

The approved collapsed-section default passed the complete check with 401 guarded
tests (395 passed, six skipped), Ruff, Pyright, and the frontend production build.
Three additional regressions cover initially closed compact/grid sections, safe
manual-only local players, and matching preview/save behavior. The setup regression
also covers additive style upgrades and their idempotency while retaining owner CSS.
