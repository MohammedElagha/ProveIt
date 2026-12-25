# Changelog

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
