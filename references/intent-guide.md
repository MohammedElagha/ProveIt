# Recovering intent

**Sources, most authoritative first:** the user's latest applicable instruction, earlier user messages and corrections, a spec file or issue the user pointed to, the request recorded in the baseline, then project documentation (CLAUDE.md, README, ADRs) for constraints only.

A later instruction replaces an earlier one that conflicts with it. Quote the replacement as the source.

1. Copy the request verbatim. If the conversation is not available (new session, compaction), say so in `sources`. Do not reconstruct what the user "probably" said.
2. Split it into requirements that can each be true or false on their own. Number them R001, R002 and so on.
   - `explicit`: stated by the user.
   - `implicit`: the request cannot work without it (a new screen must be reachable; an export must open). Mark it mandatory only if leaving it out defeats the request.
   - `constraint`: limits on how it is done ("no new dependencies").
   - `forbidden`: what must not happen ("don't touch the API"). It passes when inspection of the full change set shows it did not.
3. Give each one a `source` (short quote or file and line), a `verification_method`, and an `acceptance` that someone could check.
4. List ambiguities. `material: true` only if the possible readings give materially different results for input the request covers, and neither the request, the project nor an established convention decides.
5. List decisions the implementer made without asking. `needs_confirmation: true` only if another answer would make the result wrong for the user. A choice that satisfies every reasonable reading of the request gets `false`; it still appears in the report.

Do not add requirements from taste or best practice: missing tests, naming or style are requirements only if the user or the project's written rules ask for them. For analysis or bug-fix tasks, the deliverable is the answer or the corrected behavior, so write the requirements accordingly.

Ask the user only when a material ambiguity prevents a reliable verdict. Ask at most three short questions, and continue with everything that does not depend on them.
