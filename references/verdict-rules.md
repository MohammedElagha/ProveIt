# Verdict rules

Implemented in `scripts/proveit_lib/verdict.py` and covered by `tests/test_verdict.py`. A model never chooses the verdict.

## 1. Unsupported claims are corrected first
- A requirement marked PASS becomes UNVERIFIED when no linked evidence supports it. Methods `execution`, `test` and `reconciliation` need evidence that was executed and did not mismatch. `inspection` and `manual` also accept inspected evidence. Illustrative evidence and altered files never count.
- NOT_APPLICABLE without an explanation becomes UNVERIFIED.
- A confirmed finding with neither evidence nor a file reference becomes potential.
- A check reported as executed and passed without recorded execution becomes inferred.

- A PASS that recorded results contradict, or that a shared failure leaves open, becomes UNVERIFIED (next paragraph).

**Shared failures.** A failed run speaks for the requirements it was recorded for (`--req`), not for everything its check or a citation names.
| The failed run or check was recorded for | Effect on a requirement reported as PASS |
| --- | --- |
| this requirement alone, or none at all | contradicted |
| others only, and one of them alone or one that is FAIL or PARTIAL | none |
| this one and others, one of which is FAIL or PARTIAL, and this one has a passed run of its own | none |
| several, and nothing shows which one failed | UNVERIFIED |

The failed check itself counts in every case. A confirmed HIGH or CRITICAL finding contradicts each requirement it names.

## 2. Reviewer statuses are merged
The worst claim wins: FAIL, PARTIAL, BLOCKED, UNVERIFIED, PASS, NOT_APPLICABLE. UNVERIFIED means "not checked", so it does not contradict a reviewer who did check. Any other disagreement needs an adjudication with a rationale, which the report shows. A decision that is better than what a reviewer found must cite evidence that holds (section 4). Otherwise it is refused and the reviewer's status stays. The same applies to NOT_APPLICABLE for a requirement that nobody could check.

## 3. The first level with a match is the verdict
| Verdict | Matches |
| --- | --- |
| **FAIL** | A mandatory requirement is FAIL or PARTIAL · a confirmed regression of MEDIUM severity or higher · any other confirmed finding, scope included, of HIGH or CRITICAL severity · a required check failed when executed |
| **BLOCKED** | A mandatory requirement is BLOCKED · an essential blocker is open |
| **NEEDS_REVIEW** | An unverified requirement · an unmet optional requirement · no applicable mandatory requirement · an unapproved OPTIONAL, UNRELATED, DESTRUCTIVE or UNKNOWN change · a changed file nobody classified · a scope review without a required scope check, or with one marked not applicable although files changed or without a reason · an open finding of a blocking class, or of MEDIUM severity or higher unless it is advisory · a confirmed LOW regression · a required check that did not run, has no recorded execution, or passed without evidence that holds · a mandatory requirement or required check reported as passed although no recorded run confirmed the behavior · an open decision that is not only about advisory findings, unconfirmed assumption or material ambiguity · unresolved reviewer conflict · a refused decision · an unavailable or unverified declared dependency of a passed requirement · a review category that was not performed · a targeted review · altered evidence · a CRITICAL or HIGH completion claim that is unsupported or contradicted · a workspace that changed during the review · user work that was lost |
| **PASS** | None of the above |

### Policy class of a finding
Severity says how bad the effect is; `policy_class` says whether the user was owed something else. Definitions: `contracts`.
- EXPLICIT_REQUIREMENT, NECESSARY_IMPLICIT_REQUIREMENT, VERIFIED_REGRESSION, MATERIAL_RISK and MATERIAL_AMBIGUITY prevent PASS at any severity. They become FAIL under the conditions in the table.
- OUT_OF_SCOPE_EDGE_CASE and OPTIONAL_IMPROVEMENT do not affect the verdict. The report lists them as advisories, together with open questions that are only about them.
- An advisory class is refused without a reason, without evidence, if a cited run missed its expectation, for HIGH or CRITICAL severity, and at MEDIUM for security or a confirmed regression. `put` rejects such a review. A refused class leaves the rules of the table in force.
- `put` also rejects a finding without a class, unless it has category `scope` or state `pre_existing`.
- How each finding is treated is stated in every detailed report: CLASSIFIED, MERGED (the finding it was merged into decides), PRE_EXISTING (does not count), SCOPE_RULE, REFUTED (evidence refuted it, so the class lapsed) or UNCLASSIFIED (older runs: the severity decides).
- An out-of-scope file is covered by a finding with an out-of-scope `classification`, also when its category is regression or it was merged, as long as that finding affects the verdict.
- An advisory class never lifts an unmet requirement, a failed check, an unrequested change or a material ambiguity in the intent; those have rules of their own.
- Making a finding advisory later is a downgrade (section 4). Of merged findings the class that weighs more is kept.

A blocker never hides a confirmed failure; the report lists both.

## 4. Dismissing and downgrading
A finding that affects the verdict keeps its severity, state and policy class unless the update cites evidence. A rationale alone is recorded and refused. The evidence must be
- a command run by `proveit_exec.py` that matched its expectation (a requirement checked by inspection also accepts inspected evidence),
- verifiable and current: same run, same code, same declared dependencies, unaltered,
- recorded for this item: `--about FUN-001` for a finding, `--req R001` for a requirement,
- different from the evidence the finding itself rests on, and more than `true` or `echo`.

Nothing that was submitted disappears. If a reviewer submits again and a finding, a FAIL, PARTIAL or BLOCKED status, or a failed required check is gone or milder, the earlier version counts until evidence for it is cited. `put` says so. A finding that was only renumbered is merged with `duplicate_of`. The report shows the original severity, state and evidence, the rationale, whether it was accepted, and earlier versions.

The script checks that the evidence is real and declared for the item. Whether the command really refutes the finding stays a judgment, so the report shows both.

## 5. Declared dependencies
Ignored files, environment variables and services are outside the fingerprint of the code. `proveit.py depend --run ID --file PATH --env NAME --external TEXT --req R001` declares those that a conclusion needs. Only declared things are looked at.
- File or variable: every later evidence item records a keyed digest of its state. If it changes, the evidence is STALE. Evidence recorded before the declaration has to be repeated. Missing means unavailable.
- Service: unverified until a command recorded with `--about D001` matches. The latest one counts.
- A PASS that needs something unavailable or unverified becomes UNVERIFIED.

Values and content are never stored. The digest uses a random key per run and stays out of reports. Values of declared variables with six or more characters are masked in recorded text. A file must be a single regular file inside a reviewed repository.

## Exceptions
- Pre-existing findings and check failures never affect the verdict.
- The user can approve a scope finding. The approval must cite the user's words; it needs no evidence and covers only the files of that finding. Failed requirements, defects and regressions cannot be waived; the user can still choose to merge.
- Merging duplicates never softens a result: the kept finding takes the worst severity and state, and a regression merged into another kind of finding still counts as a regression.
- A passed requirement or check that cites evidence with the outcome `mismatched` adds NEEDS_REVIEW.
- A passed scope check needs a current diff recorded with `proveit.py diff --record`; a test run does not support it. `put` rejects a review whose required check (any check of the scope review) passed without evidence.
- Runs made by 1.0.x keep their rules: such a check is listed as MEDIUM and does not decide the verdict, and a missing scope check is not reported.
- An open optional blocker leads to NEEDS_REVIEW, not BLOCKED.

## Metrics
Computed by `scripts/proveit_lib/metrics.py` from the same model. Percentages are rounded down; with nothing to measure they are `N/A`.
| Metric | Definition |
| --- | --- |
| Completion claim precision | Verified claims / all claims. A claim is a requirement that any reviewer called PASS, a check reported as passed, an entry of `claims`, or a statement that the script found (see below). CONTRADICTED: recorded results, a severe confirmed finding or the final status say otherwise. UNSUPPORTED: no sufficient evidence |
| Evidence coverage | Requirements with FULL coverage / applicable requirements. FULL: current evidence of the required kind, recorded for this requirement, settles PASS or FAIL. PARTIAL: some real evidence. MISSING: none |
| Behavioral verification | PASSED / requirements that need execution, plus behavioral checks not linked to one. Scope checks that only read the diff are left out. FAILED: a recorded run showed it. Without one the result is NOT_TESTED, also for the missing part of a PARTIAL requirement |
| Execution provenance | Items with a complete, current origin / executed and inspected items. STALE: the reviewed code or commit differed, or the item or its file predates the run. UNRELATED: from another run or another repository, or linked to nothing. UNVERIFIABLE: missing facts, a changed hash, or a command that ran outside the reviewed code |
| Unproven claims | Unsupported and contradicted claims, one entry per problem. CRITICAL: mandatory requirement. HIGH: required check, or a statement linked to no requirement. MEDIUM: optional requirement. LOW: optional check |

CRITICAL and HIGH entries lead to NEEDS_REVIEW if no other rule already covers them. The percentages themselves never decide a verdict.

### Failed runs
A failed run recorded with `--req` contradicts that requirement even when nobody cites it. Two things settle it:
- **A later success of the same check.** Command, folder, input, expectation, requirement, run, commit and fingerprint of the reviewed code must all be recorded and equal. A masked value in the command counts as unknown. The report keeps listing the failure with the run that superseded it.
- **An adjudication** that names the failed run (`E003`) in its rationale and cites evidence that holds (section 4).

### Statements found by the script
When a run starts, fixed patterns (English and Arabic, `scripts/proveit_lib/claims.py`) search the added lines of text files, new comments, commit messages since the base, the file given with `--implementer-output`, and claims kept by the optional Stop hook. Nothing found is dropped:
| Statement | Settled by |
| --- | --- |
| "All tests pass", "everything is done" | Recorded results: a matching `test_output` without a failed test, or all applicable requirements verified |
| Specific, for example "verified with 10,000 users" | An entry of `claims` with its id in `found_ids` or the same words, or a `claim_dismissals` entry with a reason. Otherwise UNSUPPORTED, HIGH |
| Hedged or limited, for example "should work" | The same. Otherwise listed as MEDIUM, which does not decide the verdict |

A sentence with two claims is listed as two. Lists below "Completed:", ticked boxes and "done" table cells count as claims; lists below "To do:" do not.

The search is never complete: plain descriptions such as "The calendar respects the time zone" match no pattern. `show --reviews` prints such sentences of a message separately, and the reviewer still records what the implementer said. The report states where the script searched.

## Risk
The risk score adds the weights of the factors found in the change: affected domains, schema, API, shared code, removed code, weakened tests, dependencies, breadth, missing tests and missing baseline. Further factors look at what statements do, comments excluded: writing a balance, checking a signature, changing state together with locks or transactions or when the request demands concurrent or atomic behavior, bulk updates, and messages or charges that cannot be undone. Words in the request alone never raise the risk. Authentication, money, data deletion, tenant isolation, schema changes and possible secrets set a minimum of HIGH, even for one line. LOW suggests quick, MEDIUM standard, HIGH and CRITICAL deep. The report shows every change of the level.

Three separate statements:
- **Risk** is how much can go wrong with this task. It is computed at the start and again when the intent is stored, where the coordinator can raise it with a reason. It never falls, and the mode rises with it unless the user chose the mode. After the review, a confirmed HIGH or CRITICAL finding, or a MEDIUM one that is a security problem, a regression or a material risk, raises it to MEDIUM or HIGH. The synthesis can lower it only if no critical domain and no such finding stands against that.
- **Worst finding** is the highest severity that counts.
- **Verification confidence** is HIGH if independent reviewers covered every requirement and no claim is unproven, LOW if a mandatory requirement is unverified or blocked, evidence is missing or the code changed, otherwise MEDIUM.

If the risk is MEDIUM or higher, no reviewer agent took part and the verdict so far is not FAIL, `show --reviews` asks for independent reviewers, and the report lists their absence as a limitation. A FAIL stands without them. None of this changes the verdict rules.
