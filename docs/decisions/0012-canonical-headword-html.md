# ADR 0012: Fetch HTML for the selected canonical headword

Date: 2026-12-05. Status: accepted and implemented.

## Context

A lookup query can resolve to a different Diki headword. For example, a response
for `surveyed` can resolve to `survey` while containing only a subset of the content
shown by a direct `survey` query. The resource cache also retains alias responses
under missing canonical-headword keys to support offline preparation. The retained
source URL is preserved, but previously lookup parsed that copied response as if it
were fetched directly for the canonical headword.

## Decision

1. Use the original query response to resolve the entry and validate any explicitly
   selected headword. Capture the `href` attached to that exact headword in its
   selected English→Polish entry.
2. When the selected headword is lexically different from the lookup query, fetch
   and parse the HTML at that headword's actual Diki link. This applies to automatic
   unique-entry resolution and explicit headword choices. Do not synthesize a
   `?q=<headword>` URL as a substitute for the link.
3. Resolve relative links against Diki's HTTPS origin and accept only the
   `www.diki.pl/slownik-angielskiego` endpoint with a nonempty `q` parameter. Do not
   follow redirects; request the validated link directly.
4. Before reusing cached HTML, compare its recorded source URL with the selected
   headword link. A cache entry populated from another URL must be fetched from the
   selected link. Case-only reuse follows the case-distinction rules in ADR 0005.
5. If the required link is missing or its HTML cannot be fetched, including while
   offline, return a clear error naming the headword and failure. Do not silently
   fall back to the original alias response or construct a replacement URL.
6. Preserve the original query and source occurrence for draft identity and queue
   completion. The resolved headword remains the selected dictionary/card identity.

## Consequences

- Alias responses can remain under canonical cache keys with their original source
  metadata, but lookup does not treat them as HTML from the canonical headword link.
- The selected headword's own Diki link is the canonical resource identity for this
  lookup; an absent or unsafe link prevents canonical retrieval.
- Offline processing of an alias requires a valid snapshot from its canonical link;
  an alias-only snapshot now produces an actionable fetch error.
- Ordinary hits whose recorded source URL matches the headword link continue to reuse
  retained HTML without a request.
- This narrows the offline alias-copy behavior described by ADRs 0005 and 0007; it
  does not alter headword resolution, casing, source consumption, or selected-entry
  Anki matching.

## Verification

Offline regressions cover alias resolution followed by canonical-link retrieval,
replacement of an alias-sourced canonical cache entry, selected ambiguous headwords,
reuse of a verified canonical snapshot, and explicit failure when canonical HTML is
unavailable.

A read-only local cache audit on 2026-12-05 verified all 3,578 indexed HTML files.
It found 254 source-query/headword differences beyond case alone, 485 case-only
differences, and 96 rows where an alias source query resolves to a headword matching
the cache key. These counts describe the local snapshot after the owner explicitly
refreshed `survey`; they are not historical counts from before that refresh.
