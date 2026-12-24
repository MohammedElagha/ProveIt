# Verdict rules

Implemented in `scripts/proveit_lib/verdict.py` and covered by `tests/test_verdict.py`. A model never chooses the verdict.

## 1. Unsupported claims are corrected first
- A requirement marked PASS becomes UNVERIFIED when no linked evidence supports it. Methods `execution`, `test` and `reconciliation` need evidence that was executed and did not mismatch. `inspection` and `manual` also accept inspected evidence. Illustrative evidence and altered files never count.
- NOT_APPLICABLE without an explanation becomes UNVERIFIED.
- A confirmed finding with neither evidence nor a file reference becomes potential.
- A check reported as executed and passed without recorded execution becomes inferred.

## 2. Reviewer statuses are merged
The worst claim wins: FAIL, PARTIAL, BLOCKED, UNVERIFIED, PASS, NOT_APPLICABLE. UNVERIFIED means "not checked", so it does not contradict a reviewer who did check. Any other disagreement needs an adjudication with a rationale, which the report shows.

## 3. The first level with a match is the verdict
| Verdict | Matches |
| --- | --- |
| **FAIL** | A mandatory requirement is FAIL or PARTIAL · a confirmed regression of MEDIUM severity or higher · any other confirmed finding, scope included, of HIGH or CRITICAL severity · a required check failed when executed |
| **BLOCKED** | A mandatory requirement is BLOCKED · an essential blocker is open |
| **NEEDS_REVIEW** | An unverified requirement · an unmet optional requirement · no applicable mandatory requirement · an unapproved OPTIONAL, UNRELATED, DESTRUCTIVE or UNKNOWN change · a changed file nobody classified · another open finding of MEDIUM severity or higher · a confirmed LOW regression · a required check that did not run, or has no recorded execution · an open decision, unconfirmed assumption or material ambiguity · unresolved reviewer conflict · a review category that was not performed · a targeted review · altered evidence · a workspace that changed during the review · user work that was lost |
| **PASS** | None of the above |

A blocker never hides a confirmed failure; the report lists both.

## Exceptions
- Pre-existing findings and check failures never affect the verdict.
- The user can approve a scope finding. The approval must cite the user's words. Failed requirements, defects and regressions cannot be waived; the user can still choose to merge.
- Merging duplicates never softens a result: the kept finding takes the worst severity and state, and a regression merged into another kind of finding still counts as a regression.
- A passed requirement or check that cites evidence with the outcome `mismatched` adds NEEDS_REVIEW.
- An open optional blocker leads to NEEDS_REVIEW, not BLOCKED.

## Risk
The risk score adds the weights of the factors found in the change: affected domains, schema, API, shared code, removed code, weakened tests, dependencies, breadth, missing tests and missing baseline. Authentication, money, data deletion, tenant isolation, schema changes and possible secrets set a minimum of HIGH, even for one line. LOW suggests quick, MEDIUM standard, HIGH and CRITICAL deep. The orchestrator may change the level with a reason, and the report shows both levels.
