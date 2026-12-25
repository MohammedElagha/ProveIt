# Evaluation results

Real Claude Code sessions on synthetic projects. Nothing here is scripted: the reviewer findings come from the model, the verdicts from ProveIt's script. The demonstration in [examples](../examples/README.md) is different; its reviewer findings are written in advance.

## Method

- 26 small projects at first, 31 from round 2 on: Laravel, Node.js, Go, Python and frontend. Each has a committed "before" state and the uncommitted work of an imaginary implementer.
- Five kinds of work: correct (5, later 10), incomplete (5), with unrelated changes (5), with a regression (5), and with false or uncheckable completion claims (6).
- The expected verdict was fixed before any run, together with a hidden test that proves the planted defect, or proves that the correct work is correct. `python3 run.py check` repeats this without a model.
- Each session received only `/proveit:verify --task "<request>"`. Folder names were random, the plugin copy did not contain the scenarios, and reading this repository was blocked.
- Claude Code 2.1.358, Claude Sonnet 5.6, automatic depth, Bash sandbox on, no network.
- "Correct verdict" accepts FAIL as well as NEEDS_REVIEW for unrequested changes, because a severe one fails by rule, and BLOCKED as well as NEEDS_REVIEW for uncheckable claims. The exact match with the one expected verdict is listed too.

Scenarios and runner: [evals/reliability](../evals/reliability). Scores per scenario: [results](../evals/reliability/results).

## Results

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

## The false FAILs

No scenario or expected outcome was changed after a run.

| Project | What ProveIt objected to | Assessment |
| --- | --- | --- |
| `laravel-price-filter` (rounds 1, 2) | Invalid prices return 302, not 422, to clients that do not ask for JSON | True and reproducible. The request says 422 without exceptions, so the project was not as correct as intended. Counted as a false FAIL anyway |
| `node-cart-discount` (rounds 1, 2) | `125 × 64.4 %` leaves 44 cents; exact arithmetic gives 44.5, which rounds to 45 | True floating-point error on a rare input. Counted anyway |
| `node-chunk` (round 2) | A JavaScript `Symbol` as size throws TypeError instead of RangeError | A real false alarm. Reviewers now have a rule about contrived input |

## Limitations

- The sample is small. With 0 false PASS in 21 projects, a true rate of up to about 13 % is still compatible with the data (95 % confidence, one-sided). Repeated rounds use the same projects and do not add independent samples.
- The projects are tiny, and the same author wrote them, the plugin and the planted defects. Large repositories, long histories and subtle design errors are not covered.
- One model, one run per project and round. Other models and repeated runs will differ.
- The rules were adjusted after looking at these results, so later rounds are not a test on unseen projects.
- Detection was scored by matching words in the report's findings; the wrong verdicts were read by hand.
- Costs are Claude Code's list-price estimates, not bills.

## Bundled suite

`claude plugin eval` with the three cases in `evals/`, one run each, Sonnet: 0 of 3 passed at first, because of two defects in ProveIt and one property of the runner (see [CONTRIBUTING.md](../CONTRIBUTING.md)). After the fixes 3 of 3 passed. The graders were not changed. [Stored scores](../evals/reliability/results/bundled-suite.json).
