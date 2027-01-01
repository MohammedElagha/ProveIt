# Changelog

## 1.1.0 - 2027-01-01

Reports now measure how well claims are proven, and risky changes get independent reviewers more often. Verdicts can differ from 1.0.1 on the same work, because PASS needs more evidence.

- Five metrics in every report format, in English and Arabic: completion claim precision, evidence coverage, behavioral verification, execution provenance and unproven claims. They are computed by a script, without model calls. An undefined percentage is `N/A`.
- Evidence records the run id, the Git commit, where the command ran and a fingerprint of the reviewed code. Evidence that is stale, or comes from another run or another repository, no longer supports a PASS. An output file that is older than the run does not prove an execution in it.
- A failed run recorded for a requirement, but not cited by any reviewer, now prevents PASS. It is settled by a later success of the same check in the same context, or by an adjudication that names it and cites evidence. The report keeps showing it.
- Dismissing or downgrading a finding, or deciding a requirement better than a reviewer did, needs a current recorded command for exactly that item (`proveit_exec.py --about`, `--req`). Otherwise the decision is refused and the original counts. Submitting a review again cannot drop a finding. Reports show the original, the reason and earlier versions.
- Every scope review needs a required scope check; leaving it out prevents PASS. `not_applicable` is accepted only with a reason and only if no file changed. A passed scope check must cite the diff it read. `proveit.py diff --record` shows all changed files in one call and stores them as evidence. A review whose required check passed without evidence is rejected, and such a check prevents PASS.
- A mandatory requirement or required check that is reported as passed, but that no recorded run confirmed, prevents PASS. Reading a diff no longer counts as untested behavior, and the missing part of a partly met requirement is listed as not tested instead of failed.
- A finding merged into one that the user approved no longer disappears, unless it is a scope finding about the same files.
- Findings carry a `policy_class` with a reason: requirement, regression, material risk and material ambiguity prevent PASS at any severity; an edge case outside the request or an optional improvement is an advisory that the report lists without holding the verdict. Advisory classes need evidence and are refused for severe findings. A question that is only about advisories no longer holds the verdict.
- If a review without independent reviewers ends at MEDIUM risk or higher and is not already FAIL, a functional and a regression reviewer are asked for. Together with the better risk rating, more changes get independent reviewers. Reviews cost more on average: $0.48 instead of $0.35 in the evaluation.
- Risk considers what the changed statements do (moving money, checking signatures, changing shared state, bulk updates, irreversible actions) together with the request. It is assessed again when the intent is stored and after the review, and never lowered to save cost. Before, a concurrent money transfer was rated LOW and reviewed without independent reviewers.
- Reports separate the risk of the task, the worst finding and the confidence in the verification.
- A failed run or check counts against the requirements it was recorded for, not against every linked one. If it is unclear which one failed, they are unverified. A contradicted requirement is no longer listed as passed.
- Every finding that can be acted on needs a `policy_class`, duplicates included. Reports say how merged, pre-existing and refuted findings are treated. An out-of-scope change filed as a regression is no longer reported as a change without a finding.
- `proveit.py depend` declares ignored files, environment variables and services that a requirement needs. Changes make evidence stale, and missing or unreached ones leave the requirement unverified. Values are never stored.
- Completion claims are found in commit messages, changed text, new comments, the file given with `start --implementer-output`, and Claude's last messages if automation is on. Sentences with several claims are split, and lists, tables and doc comments are read. Specific claims that the review did not settle prevent PASS; hedged ones are listed.
- The synthesis accepts optional `claims` and `claim_dismissals`.
- Git ignores a repository's `core.trustctime` and `core.checkStat` settings during a review, because they can hide edits.
- The recorded working directory is redacted.
- Added a deterministic evaluation without a model in `evals/deterministic`. Corrected two reliability projects that were labeled correct but had a real defect, one of them twice.
- Evaluated in real sessions on all 31 projects: 30 accepted verdicts, no faulty project approved, one correct project wrongly BLOCKED. See [evaluation results](docs/evaluation-results.md).
- Added a verification guide and a case study in English and Arabic, and a backlog for 1.2.0.
- Runs and reports made by 1.0.x still work; their missing provenance is reported as unverifiable and does not change the verdict.

## 1.0.1 - 2026-12-25

Fixes for defects found by running the evaluation suite and 31 reliability scenarios.

- With Claude Code's Bash sandbox on, its placeholder files were reported as unrequested changes. They are now skipped, and the report says so.
- Ordinary values such as `MAX_TOKENS = 16384`, and test names after `PASS:`, are no longer masked in diffs and evidence, and no longer raise the risk level.
- More credential formats are masked: npm, SendGrid and Azure keys, Slack webhooks, `mysql -p`, other Authorization schemes, cookies, `curl -u`, `APP_KEY`, and passwords made of words in uppercase settings.
- An unwritable state folder is explained, with the setting that fixes it.
- Reports could not be built inside `claude plugin eval`, which hides folders that contain a `report.html`. The template is now `page.html`.
- Without a regression review, reports say "not reviewed separately" instead of zero regressions.
- Review rules: a regression is labeled as one by every reviewer; a claim nobody can check is unverified, not a confirmed defect; contrived input does not fail a requirement; changelog entries and tests that belong to the requested change are not unrequested; empty lists must be written out.
- Added the original specification, the reliability evaluation and its results.

## 1.0.0 - 2026-12-24

First release.

- Nine skills: verify, baseline, intent, completeness, scope, functional, regression, evidence, report.
- Four independent reviewer agents: requirements, scope, functional, regression.
- Baselines for clean, dirty, empty, detached, multi-worktree and multi-repository projects, and for folders without Git.
- Change collection with attribution, review signals and a transparent risk score.
- Evidence recorder with real exit codes, redaction, hashes and refusal of common destructive commands.
- Rule-based verdict that lowers claims without supporting evidence.
- Terminal, Markdown, standalone HTML and JSON reports from one model, in English and Arabic.
- Opt-in automation: one baseline and one reminder per session.
