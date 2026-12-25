# Self-verification

ProveIt reviews itself against its [original specification](specification.md) with `/proveit:verify deep visual against docs/specification.md`, four independent reviewer agents and Claude Opus 5.6. The specification is the committed base; all other files are the work under review.

## Reviews

| Review | Verdict | Requirements verified | Not verified |
| --- | --- | --- | --- |
| 1: before 1.0.0, 2026-12-24 | FAIL | 25 of 37 | 4 partial, 8 unverified |
| 2: draft of 1.0.1, 2026-12-25 | FAIL | 40 of 45 | 3 partial, 2 unverified |

Each review splits the specification into requirements again, so the totals differ. No review reported a confirmed regression.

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

- Windows, and opening the example workbook in Microsoft Excel.
