# Self-verification

ProveIt reviews itself against its [original specification](specification.md) with `/proveit:verify deep visual against docs/specification.md`, four independent reviewer agents and Claude Opus 5.6. The specification is the committed base; all other files are the work under review.

## Reviews

| Review | Verdict | Requirements verified | Not verified |
| --- | --- | --- | --- |
| 1: before 1.0.0, 2026-12-24 | FAIL | 25 of 37 | 4 partial, 8 unverified |
| 2: draft of 1.0.1, 2026-12-25 | FAIL | 40 of 45 | 3 partial, 2 unverified |
| 3: commit 1ebb458, 2026-12-25 | FAIL | 36 of 42 | 1 partial, 1 blocked, 4 unverified |

The findings, checks and reasons are stored in [self-reviews](self-reviews). Each review splits the specification into requirements again, so the totals differ. No review reported a confirmed regression.

### Targeted check after review 3

Not a full or independent review: the author's session checked only the open items and recent changes. There is **no PASS**; the last full verdict is FAIL, and a full review of the final code is pending.

| Open item of review 3 | Result |
| --- | --- |
| R024 Redaction | Fixes covered by tests; one documented limitation remains |
| R032 Installation | `marketplace add` and `install` from GitHub worked in an empty configuration; the files were identical to the repository |
| R013 Arabic HTML | Rendered in Chrome and viewed: right-to-left layout is correct. English items in an Arabic list keep their bullet on the left |
| R035 No license, badges or unsupported figures | GitHub reports no license; no badges; result records are stored |
| R039 No force push or release | GitHub's activity log shows only normal pushes; there are no releases |
| R042 Final chat response | Cannot be checked in a repository |

All nine skills ran in real sessions after the first 1.0.1 fixes: `verify` in the evaluation, seven from the copy installed from GitHub, and `report` in Arabic on the final code.

### Findings of review 3

| Finding | Result |
| --- | --- |
| FUN-001 Redaction hid ordinary values such as `MAX_TOKENS` | Fixed: key names are matched word by word. The check also showed that Go test names after `PASS:` were hidden |
| FUN-002 npm, SendGrid and Azure keys, Slack webhooks, `pwd=` and `mysql -p` were not masked | Fixed with tests |
| REQ-001 Passwords made of plain words in YAML and lowercase settings are not masked | Fixed for uppercase keys. For lowercase keys they look the same as code, so this stays a documented limitation |
| REG-001 (potential) Without Git, a hidden baseline file was listed as deleted | Confirmed with a test and fixed |
| SCO-001, REQ-002 Results were stated without stored records | Records added |

The blocked and unverified requirements came from commands the review was not allowed to run (installation, GitHub queries, opening a screenshot), and from the final chat response, which does not exist during a review.

### Findings of review 2

| Finding | Result |
| --- | --- |
| FUN-001, REQ-001 Some credential formats were not masked | Fixed with tests |
| REG-001 (potential) A baseline file hidden by the Bash sandbox could be reported as lost work | Confirmed with a test and fixed |
| FUN-002 Version 1.0.1 was not published yet | True at that time; the review ran before publishing |
| REQ-002 Documents contradicted each other; the Arabic README had no evidence section | Corrected |
| SCO-001 The reliability evaluation goes beyond the original specification | Requested later by the owner; now noted in the specification file |

### Findings of review 1

| Finding | Fix |
| --- | --- |
| FUN-001 A baseline of a parent folder was not found again | Lookup uses all repositories below the folder |
| FUN-003 One classification covered same-named files in every repository | Ambiguous paths need the repository name |
| REQ-001 Redaction masked ordinary code | Comparisons, indexing and attribute access are kept |
| REQ-002, FUN-002, FUN-005 Some credentials were not masked | Option values and commit subjects are masked |
| REQ-003 Some Python projects were not detected | Test folders and packages are recognized |
| REQ-004 Evidence could omit required fields | Executed evidence needs expected and observed output |
| REQ-006 Contradicting evidence was ignored | It now adds NEEDS_REVIEW |
| FUN-004, REQ-005 Apostrophes, and references with `--repo` | Both are accepted |
| FUN-006 Expected text was compared after redaction | It is compared before |
| REQ-007 Documentation gaps | Corrected in both READMEs |
| SCO-001 (potential) Git clean filters are not disabled | Not tested or changed; described in architecture.md |

## Other checks

- Real sessions on 31 synthetic projects and the bundled suite: [evaluation results](evaluation-results.md).
- Without a model: the unit and integration tests, strict plugin validation and both demonstrations. The demonstrations contain scripted reviewer findings and prove nothing about a model's judgment.
- The report's search, filter, themes, deep links and narrow layout were operated in headless Chrome for 1.0.0.

## Not verified

- Version 1.1.0 has not reviewed itself. The reviews above cover 1.0.x; 1.1.0 was checked with tests, deterministic scenarios and 31 [real sessions](evaluation-results.md#full-evaluation-of-110) on other projects.
- Windows, and opening the example workbook in Microsoft Excel.
