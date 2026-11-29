# ADR 0011: Temporary verb-form rollout before the existing-note migration

Date: 2026-11-29. Status: accepted; temporary, remove after the migration.

## Decision

Introduce meaning-linked verb-form authoring for new vocabulary using
`Basic [reverse+audio+verb_forms]` and `English::9#-verb-forms`. An existing ordinary
note found during processing continues through ordinary in-place refresh; that
action does not convert its note type or relocate its cards. Existing notes already
using the verb type can be refreshed in place under the existing preservation rules.

The owner intends to perform a separately scoped, one-time migration of eligible
existing vocabulary after full Diki HTML coverage is available. Detailed migration
eligibility, recovery of historical selected meanings, and conflicting conjugation
sets must be decided when that migration is chosen. This decision does not authorize
a collection-wide conversion now or claim full HTML coverage has been reached.

## Lifetime

After the one-time migration is completed and verified, delete this temporary ADR
and its links. Record actual completed migration behavior/evidence in the maintained
feature page. Enduring verb-form rules belong in the
[Diki contract](../contracts/diki.md#verb-forms) and
[feature explanation](../features/verb-forms.md), not this temporary decision.
