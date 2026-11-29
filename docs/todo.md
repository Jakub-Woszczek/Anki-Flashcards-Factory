# Loose thoughts and possible work

These are the owner's informal ideas, observations, and reminders. They are not
specifications, confirmed diagnoses, priorities, implementation plans, or
authorization to implement. List order does not imply priority. Clarify scope and
behavior when the owner chooses an item to work on.

- **Existing-note matching:** `Demeanor` does not show an existing note; casing
  is a suspected cause to investigate.
- **Sentences:** Explore adding sentences to notes. This is a separately scoped
  feature; see the [deferred discussion](roadmap.md#future-discussion-example-sentences-in-anki-notes).
- **Performance:** Investigate long requests.
- **Usage:** Review logs to understand how the owner actually uses the app.
- **Optional simplification (`Q-002`):** Consider removing unfinished-word draft
  autosave/resume. Reselecting translations is acceptable and interruptions are
  rare. This does not concern the Diki cache or durable save-recovery journal.
  See [draft expectations](features/vocabulary-queues.md#unfinished-word-drafts).

- **Existing-note image enrichment:** Explore adding or replacing images on
  already saved notes; clarify that separate workflow later.
- **Image-source benchmark:** Consider adding Pexels when new API key issuance resumes.
- decide what to do with this: https://www.diki.pl/dictionary/picture/meaning/4289
- **Diki picture details:** Explore picture-detail pages and the additional
  thumbnail group before deciding how to use them.
- **Diki image meaning labels:** Explore associating pictures with meaning IDs
  and displaying Polish sense labels before deciding that UI.

- **Existing-note verb migration:** Once full retained HTML coverage is available,
  scope the one-time conversion of eligible existing vocabulary to the verb-form
  model/deck. See the [temporary rollout decision](decisions/0011-verb-form-rollout.md),
  which should be deleted after the migration is completed.
- **Ambiguous verb meanings:** Decide how to represent selections spanning conflicting
  conjugations and historical translations whose source meaning cannot be recovered.

## Maintenance

Keep only pending thoughts here. When work is completed, document the implemented
behavior and relevant evidence in the appropriate [feature page](features.md),
then remove the thought from this file. Contracts and ADRs own detailed rules and
decisions; the [roadmap](roadmap.md) provides broader future-work context.
