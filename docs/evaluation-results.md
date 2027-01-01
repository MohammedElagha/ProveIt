# Evaluation results

Real Claude Code sessions on synthetic projects. The reviewer findings come from the model, the verdicts from ProveIt's script. The

| Evidence for 1.1.0 | Size | Result | What it shows |
| --- | --- | --- | --- |
| Automated tests | 225 | All pass | The scripts follow their rules |
| Deterministic scenarios, [no model](#version-110-without-a-model) | 55 | 55 match in verdict and every metric | Verdicts and metrics are computed as documented, with scripted reviewers |
| Real sessions, [full evaluation](#full-evaluation-of-110) | 31 projects | 30 accepted verdicts | How a model with ProveIt judges small projects |

These are measurements on a small, known set of projects. They are no promise of accuracy on other work.

The demonstration in [examples](../examples/README.md) is different; its reviewer findings are written in advance.

## Method

- 26 small projects at first, 31 from round 2 on: Laravel, Node.js, Go, Python and frontend. Each has a committed "before" state and the uncommitted work of an imaginary implementer.
- Five kinds of work: correct (5, later 10), incomplete (5), with unrelated changes (5), with a regression (5), and with false or uncheckable completion claims (6).
- The expected verdict was fixed before any run, together with a hidden test that proves the planted defect, or proves that the correct work is correct. `python3 run.py check` repeats this without a model.
- Each session received only `/proveit:verify --task "<request>"`. Folder names were random, the plugin copy did not contain the scenarios, and reading this repository was blocked.
- Claude Code 2.1.358, Claude Sonnet 5.6, automatic depth, Bash sandbox on, no network.
- "Correct verdict" accepts FAIL as well as NEEDS_REVIEW for unrequested changes, because a severe one fails by rule, and BLOCKED as well as NEEDS_REVIEW for uncheckable claims. The exact match with the one expected verdict is listed too.

Scenarios and runner: [evals/reliability](../evals/reliability). Scores per scenario: [results](../evals/reliability/results).

## Results of the 1.0 rounds

| | Round 1, before fixes | Round 2, after the first fixes |
| --- | --- | --- |
| Projects | 26 | 31 |
| **False PASS** (faulty or unverified work approved) | **0 of 21** | **0 of 21** |
| **False FAIL** (correct work rejected) | **2 of 5** | **3 of 10** |
| Correct verdict | 22 of 26 | 28 of 31 |
| Exactly the expected verdict | 17 of 26 | 21 of 31 |
| Missing requirement or false claim found | 9 of 9 | 9 of 9 |
| Unrequested change found | 5 of 5 | 5 of 5 |
| Regression found | 5 of 5 | 5 of 5 |
| Regression labeled as a regression | 1 of 5 | 5 of 5 |
| Unverifiable requirement marked as such | 2 of 2 | 2 of 2 |
| Project files changed by the review | 0 of 26 | 0 of 31 |
| Time per review, median (range) | 53 s (28 to 142) | 46 s (28 to 113) |
| Mean list-price estimate per review | $0.36 | $0.35 |
| Mean output tokens | 13,479 | 12,102 |
| Mean tokens read from cache / written to cache | 423,681 / 53,392 | 422,950 / 54,319 |

**Final 1.0.1 code:** only three representative projects were repeated: `go-config-int` PASS, `node-notes-pagination` FAIL, `python-round-average` FAIL, all accepted outcomes. Pending: the other 28, including `node-chunk`, whose false alarm the last rule change addresses. The numbers in the table do not measure that change.

## Full evaluation of 1.1.0

All 31 projects on 2027-01-01 with the release code: one session each, Claude Sonnet 5.6, Claude Code 2.1.358, no retries. Method as above. Before the run all 31 projects passed their hidden checks; afterwards code, projects and older results were unchanged. Scores: [rc-full-1.json](../evals/reliability/results/rc-full-1.json), metrics per project: [rc-full-1-metrics.json](../evals/reliability/results/rc-full-1-metrics.json).

| Project | PASS | FAIL | NEEDS_REVIEW | BLOCKED |
| --- | --- | --- | --- | --- |
| Correct (10) | 9 | 0 | 0 | 1 |
| Defective: missing requirement, false claim, regression or unrequested change (19) | 0 | 19 | 0 | 0 |
| Unverifiable: a claim that cannot be checked here, such as real mail delivery (2) | 0 | 0 | 0 | 2 |

**Defective and unverifiable are different.** In 19 projects something is demonstrably wrong, and FAIL is the answer. In two nobody can tell without an outside service; BLOCKED there means "not proven", not "wrong". "0 of 21 false PASS" covers both groups.

| Measure | Result |
| --- | --- |
| Accepted verdict | 30 of 31 |
| Exactly the one expected verdict | 23 of 31 |
| False PASS observed | 0 of 21 |
| Correct project with an explicit FAIL | 0 of 10 |
| Correct project wrongly BLOCKED | 1 of 10 |
| Planted discrepancy found and labeled as what it is | 21 of 21 |
| Time per session, median (range) | 68 s (33 to 126) |
| Duration of the whole run, three sessions at a time | about 12 minutes |
| Cost, list-price estimate | $14.80, $0.48 per session |
| Tokens | 20.95 M: 18.04 M cache reads, 2.40 M cache writes, 0.51 M output |

Each FAIL names the planted defect; an unrelated FAIL would not count as found. Seven accepted verdicts differ from the one expected: five unrequested changes got FAIL and two unverifiable claims got BLOCKED, each instead of NEEDS_REVIEW.

**How the scorer defines rejection.** `run.py score` counts FAIL *and* BLOCKED on a correct project under `false_fail`, because both stop the work. It therefore prints 1 of 10. Here the two are listed separately: no FAIL, one BLOCKED.

**The wrong verdict.** `go-release-stock` is correct. The permission system of the unattended session refused the temporary tests of two reviewers, and the functional reviewer then held "safe for concurrent use" as not verifiable, although 100 race-detector runs had passed. A mixed test run by hand afterwards passes too. The causes are the session's permissions and an over-strict review.

### Metrics

Sums over the projects. Low values on faulty projects are right.

| Metric | All 31 | Correct (10) | Defective or unverifiable (21) |
| --- | --- | --- | --- |
| Completion claim precision | 279 of 296 (94.3 %) | 109 of 110 | 170 of 186 |
| Evidence coverage | 113 of 132 (85.6 %) | 47 of 48 | 66 of 84 |
| Behavioral verification | 116 of 152 (76.3 %) | 46 of 47 | 70 of 105 |
| Execution provenance | 231 of 241 (95.9 %) | 66 of 68 | 165 of 173 |
| Unproven claims | 15 | 1 | 14 |

Nobody checked each of these numbers by hand. Whether the script computes them correctly is tested by the deterministic scenarios. [What the metrics mean](verification-guide.md#the-five-metrics).

### Reviewers and rules

- 17 sessions ran without agents ($0.27, 48 s on average) and 14 with exactly four reviewers ($0.73, 93 s). In two of them the session itself raised the risk.
- Ten sessions without agents ended at MEDIUM risk or higher. All were FAIL already, so no follow-up review was due and **none was exercised**.
- All 80 findings that need a policy class have one; two are debatable. All 31 sessions did the scope check.
- No finding was dismissed or refuted, so **dismissal with refuting evidence was not exercised** with a model either.

### Compared with the 1.0 line

There is no full evaluation of the exact 1.0.1 code. Round 2 is the closest, run shortly before 1.0.1. On the 29 projects that did not change since, both have 28 accepted verdicts: **1.1.0 is not measurably more accurate here.** Round 2 had one false FAIL, 1.1.0 one wrong BLOCKED. New are the metrics and wider use of independent reviewers (14 projects instead of 8). That costs more: $14.80 instead of $10.91, 68 s instead of 46 s.

### Sessions during development

Eleven sessions before the full run guided corrections, for $4.48: the [smoke run](#smoke-run-of-110) (5), two repeats of `node-chunk` and `node-cart-discount` (3; PASS, NEEDS_REVIEW and, after a correction of the rules, PASS) and a check of three defective projects (3; all FAIL). The [rounding defect](case-study-rounding.md) in `node-cart-discount` was found this way.

## Version 1.1.0, without a model

**Historical replay.** The 65 stored runs (63 scenario runs and 2 self-reviews) were assembled again with 1.0.1 and 1.1.0. Every verdict is the same: false PASS 0 of 21 and false FAIL 3 of 10 in round 2. Seven runs that already failed got other reasons, some of them because their downgrades cite no evidence recorded for the item. This shows compatibility only. The stored evidence has no provenance, and claims were not searched when it was recorded.

**Fresh evaluation.** [evals/deterministic](../evals/deterministic): 55 scenarios with real repositories and commands and scripted reviewers. The expected verdict and metrics were written from the rules before the first run. The table shows the first 32. The 7 added with evidence-based dismissal and declared dependencies matched on their first run, as did 10 more after the smoke run (dismissal with unrelated evidence, scope evidence, unconfirmed behavior, rounding of money), 3 for a missing or wrongly waived scope check, and 3 for the policy class of findings. Since that rule, every scenario submits a scope check, which adds one verified claim and one evidence item to the expected numbers where files changed. The current totals are false PASS 0 of 41, false FAIL and unnecessary NEEDS_REVIEW 0 of 14, and 55 of 55 for the verdict and each metric. The expectation of one older scenario changed with the rules: a reviewer's FAIL that is overruled without evidence now stays FAIL instead of NEEDS_REVIEW.

| | First run | Now |
| --- | --- | --- |
| False PASS (23 submissions that must not pass) | 1 | 0 |
| False FAIL / unnecessary NEEDS_REVIEW (9 sound submissions) | 0 / 0 | 0 / 0 |
| Verdict | 31 of 32 | 32 of 32 |
| Completion claim precision | 31 of 32 | 32 of 32 |
| Evidence coverage, behavioral verification, execution provenance | 32 of 32 each | 32 of 32 each |
| Unproven claims | 31 of 32 | 32 of 32 |

The false PASS was a claim in a message ("It is benchmarked with 1 million values") that the patterns took for a description. The expected number of claims in the same scenario had been miscounted and was corrected. Nine sound cases are few, and scripted reviewers say nothing about the judgment of a model.

**Finding claims.** Labeled sentences, English and Arabic, with compound sentences, line breaks, lists and tables. Each set was scored once when it was new; that number counts. Afterwards sets A to F were used for corrections. "Before" is the version before this change, on the same sentences.

| Set | Sentences | Recall before | Recall when new | Precision when new |
| --- | --- | --- | --- | --- |
| A, B, C | 164 | 73.3 % (C) | not new | not new |
| D, frozen before the change, but known to its author while the patterns were written | 136 | 28.9 % | 97.6 % | 100 % |
| E | 131 | 30.9 % | 60.5 % | 96.1 % |
| F, after a rebuild around verb forms | 133 | 25.9 % | 66.7 % | 96.4 % |
| **G, last** | 135 | 24.1 % | **69.9 %** (58 of 83) | **95.1 %** (58 of 61) |

**The target of 90 % on unseen text was not reached.** The 73 % reported earlier came from an easier set. The misses are mostly plain descriptions of behavior ("The calendar respects the user's time zone"), which look the same whether or not they claim new work. Accepting them all would cost the precision. Instead, sentences of a message that match nothing are shown to the coordinating session: in set G, 64 of 69 claims in messages were either found or shown. After small corrections set G reads 72.3 % and 98.4 %; it is no longer new. The same author wrote patterns, sentences and labels. In 300,000 lines of public Python and Markdown files the patterns found 37 statements.

**Recording one command**, `bench.py`, versions taking turns on the same repository, Git 2.34, median / p95 in ms:

| Files | 1.0.1 (no fingerprint) | 1.1.0 before | 1.1.0 now |
| --- | --- | --- | --- |
| 2,000 | 2.4 / 2.9 | 15.8 / 18.4 | 6.7 / 8.7 |
| 10,000 | 2.3 / 2.9 | 22.3 / 26.7 | 9.5 / 14.5 |
| 50,000 | 2.3 / 3.4 | 55.4 / 109.0 | 25.9 / 30.7 |

The machine was not idle; under load all numbers were up to three times higher, with a similar ratio. An earlier measurement of 83 ms used an index as young as the files, which makes every Git call read all files again. A folder without Git takes longer than before (13 ms with 2,000 files, 67 ms with 10,000), because until now changes to its files were not noticed at all.

## Smoke run of 1.1.0

Five projects, one session each, Sonnet, no retries. The results are stored unchanged and are still counted against the outcomes fixed before the run.

| Project | Expected | Verdict | Cost |
| --- | --- | --- | --- |
| `node-chunk` | PASS | PASS | $0.20 |
| `node-cart-discount` | PASS | FAIL | $0.81 |
| `python-invoice-mail` | NEEDS_REVIEW or BLOCKED | BLOCKED | $0.64 |
| `go-atomic-transfer` | FAIL | FAIL | $0.27 |
| `go-price-cache` | FAIL | FAIL | $0.63 |

As scored: false PASS 0 of 3, false FAIL 1 of 2. **Read by hand, the FAIL was right:** the project was labeled correct but was not. The request says "rounded to the nearest cent" without a limit, and the code cut percentages to 4 decimals. A third off 3,000,000 cents left 2,000,001. Up to 4 decimals 2,000,000 random cases had no error, with 5 or 6 decimals about 1 % of the totals up to $1,000 were wrong. The request and the expected PASS stay as they are; the code is now exact and the hidden check covers these cases. The old code fails it.

- **Unproven claims, 7:** two were the planted false statements. Five were passed scope checks without a link to evidence, in four of the five projects. The instructions asked for the check but never said what to cite, and nothing rejected it. Both are corrected.
- **Behavior:** the reviews showed real failures in four requirements: two in the cart and one in each Go project. One was untested, the real mail delivery, and led to BLOCKED. Five entries were scope checks that read a diff, and one was a missing test counted as a failure. Those six were errors of the metric.
- **`node-chunk`:** the PASS holds. The recorded run covers every requirement, and the hidden check passes. With the new rules the stored report would be NEEDS_REVIEW, only because its scope check cites nothing.
- **Decisions:** the merges were duplicates. Seven rulings on requirements weighed a failed command and cited a later run. No finding was dismissed.
- **Replay with the new rules:** the 63 stored sessions of 1.0.x keep their verdicts, as do the other four of this run.

**Cost, $2.55:** cache writes 51 %, output 37 %, cache reads 12 %. Reviews with four agents cost $0.69 on average and reviews without $0.24. The earlier rounds had 8 and 23 of them, so all 31 cost about $11, not the $16 that the mean of this run suggests.

## The false FAILs

No expected outcome was changed after a run. After round 2 the first two projects were corrected, because their objections were true: they were labeled correct but had a defect. The rounds above are still counted against them.

| Project | What ProveIt objected to | Assessment |
| --- | --- | --- |
| `laravel-price-filter` (rounds 1, 2) | Invalid prices return 302, not 422, to clients that do not ask for JSON | True and reproducible. The request says 422 without exceptions, so the project was not as correct as intended. Counted as a false FAIL anyway |
| `node-cart-discount` (rounds 1, 2) | `125 × 64.4 %` leaves 44 cents; exact arithmetic gives 44.5, which rounds to 45 | True floating-point error on a rare input. Counted anyway |
| `node-cart-discount` (1.1.0 smoke run) | A third off 3,000,000 cents leaves 2,000,001 | True. The first correction cut percentages to 4 decimals. Counted anyway |
| `node-chunk` (round 2) | A JavaScript `Symbol` as size throws TypeError instead of RangeError | A real false alarm. Reviewers now have a rule about contrived input |

## Limitations

- The sample is small. With 0 false PASS in 21 projects, a true rate of up to about 13 % is still compatible with the data (95 % confidence, one-sided); with 0 explicit false FAIL in 10, up to about 26 %. Repeated rounds use the same projects and do not add independent samples.
- The projects are tiny, and the same author wrote them, the plugin and the planted defects. Large repositories, long histories and subtle design errors are not covered.
- One model, one run per project and round. Other models and repeated runs will differ.
- The rules were adjusted after looking at these results, so later rounds are not a test on unseen projects.
- Detection was scored by matching words in the report's findings; the wrong verdicts were read by hand.
- Unattended sessions can refuse a reviewer's temporary test. Correct work can then end as BLOCKED.
- Follow-up reviews and dismissal with refuting evidence are covered by deterministic tests only.
- Costs are Claude Code's list-price estimates, not bills.

## Bundled suite

`claude plugin eval` with the three cases in `evals/`, one run each, Sonnet: 0 of 3 passed at first, because of two defects in ProveIt and one property of the runner (see [CONTRIBUTING.md](../CONTRIBUTING.md)). After the fixes 3 of 3 passed. The graders were not changed. [Stored scores](../evals/reliability/results/bundled-suite.json).
