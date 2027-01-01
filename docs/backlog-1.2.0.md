# Backlog for 1.2.0

Open points from the 1.1.0 evaluation. Candidates, not promises.

| # | Limitation | Evidence | Possible work | Done when |
| --- | --- | --- | --- | --- |
| 1 | Refused temporary tests can hold correct work as BLOCKED | `go-release-stock`; 34 refused calls in the full evaluation | Give reviewers a documented way to run temporary tests outside the project; say in the report that permission, not the code, was the cause | The project passes in an unattended session |
| 2 | Reviewers demand proof beyond what was recorded | Same project: 100 race-detector runs passed, and the review still blocked | Rule on when existing evidence settles concurrency | No correct project is blocked despite sufficient evidence, and no false PASS appears |
| 3 | The follow-up review was never triggered with a model | 0 due in 31 sessions | A project whose risk rises after a quick review without a FAIL | The path runs in a real session |
| 4 | Dismissal with refuting evidence was never used by a model | 0 in 31 sessions | A project that provokes a refutable finding | One accepted and one refused dismissal in real sessions |
| 5 | The rules were tuned on the evaluated projects | One author, 31 small projects, one run each | Unseen projects, preferably by other authors; repeated runs; a second model | Results are reported separately for unseen projects |
| 6 | A wrong BLOCKED is counted as a false FAIL by the scorer | 1 of 10 printed, 0 of 10 explicit FAIL | Report FAIL and BLOCKED on correct work separately | Both rates are in the score file |
| 7 | Completion claims are missed | 69.9 % recall on the last fresh set; target 90 % | Better use of the unmatched sentences rather than wider patterns | Fresh set, scored once |
| 8 | Independent reviews cost more | $0.73 against $0.27 per session | Smaller shared context for reviewers | Lower cost with equal detection on the same projects |
| 9 | Policy classes are sometimes debatable | Two cases, no effect on a verdict | More examples in the contracts | Reviewers agree on both cases |
| 10 | Windows is untested | No run | CI job | The tests pass on Windows |
| 11 | No full self-review of 1.1.0 | Last one: 1.0.1, FAIL | `/proveit:verify deep` on the release | Result published, whatever it is |
