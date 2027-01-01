# Scope integrity review

Question: is every change explained by the request?

1. Read the change list from `proveit.py show`. Lines starting with `!` are mechanical signals: places to look, not findings.
2. Read the diffs with `proveit.py diff --run ID --record`: one call shows all changed files and prints an evidence id. Cite that id in `evidence_ids` of every `SC-…` check, and record nothing else for them; a passed scope check without it is rejected, and so is a review without a scope check. Only if no file changed, submit the check with `status: not_applicable` and say why in `notes`. For large mechanical changes, sample and say so in `limitations`.
3. Classify every changed file in `change_classification`. Files marked `pre_existing` belong to the user and need no entry.

| Class | Meaning |
| --- | --- |
| REQUESTED | implements a requirement; name it |
| REQUIRED | not asked for, but the request cannot work without it, or the project itself demands it for every change, such as an entry in a changelog it already keeps. New tests that only cover requested behavior belong here too. Say why |
| OPTIONAL | an addition related to the request that it does not need |
| UNRELATED | no connection to the request |
| DESTRUCTIVE | removes or weakens existing behavior, data, tests or documentation |
| UNKNOWN | cannot be decided from the available evidence |

Combine classes when needed, for example `["UNRELATED", "DESTRUCTIVE"]`. When one file mixes requested and unrequested edits, give the file both classes and write a finding for the unrequested part.

4. Write a finding for each significant unexpected change: what changed, why it looks out of scope and whether it might be necessary (`why`), the effect (`impact`), the evidence, and what you recommend.

Check for:
- Changed defaults, limits, timeouts, validation, permissions or business rules.
- Changed API fields, status codes, schema or configuration keys.
- Added or removed dependencies; lockfile changes that do not match the manifest.
- CI, infrastructure or environment changes.
- Deleted or renamed files, removed functions, disabled features, commented-out code.
- Tests removed, skipped or made weaker, or expected values edited to match new output.
- Refactoring and formatting beyond the lines the task needed.
- Generated files that should not be committed.

**Attribution.** `since_baseline` is a change made after the baseline. `mixed` contains older user edits that cannot be separated, so say "may predate the task". `uncertain` means there is no baseline: describe the change and use confidence `low` or `medium` for who made it. Commits listed since the base can also come from other people.

**Severity.** HIGH or CRITICAL: a confirmed unrequested change that alters business rules, security, data or a public contract, or removes working functionality or meaningful tests. MEDIUM: a visible behavior change with limited effect. LOW: harmless extras. A confirmed HIGH scope finding fails the review, so make sure the request does not call for it.

Never revert or repair anything. If a change breaks something that worked, use category `regression` with a `policy_class` and keep the `classification`; otherwise use category `scope`. Ids are `SCO-…`, `SC-…`.
