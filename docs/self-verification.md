# Self-verification, 2026-12-24

ProveIt was used to review itself against its original specification before the first publication.

**Status: no PASS.** The only completed self-review returned **FAIL**. Its confirmed findings were fixed. A second review of the fixed version was cut off by a usage limit before any reviewer reported, so no verdict exists for the published version.

## Completed native review

`/proveit:verify deep` ran in Claude Code 2.1.355 with four independent reviewer agents.

| | |
| --- | --- |
| Verdict | FAIL |
| Requirements | 25 of 37 verified, 4 partial, 8 unverified |
| Executed checks | 11 of 14 passed |
| Evidence | 27 items |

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

## Native runs on synthetic projects

All nine skills were run through `claude -p`. These runs found defects that scripted tests had missed: JSON in commands was refused, long documents were refused, and `report` could not find earlier runs. All three were fixed.

| Run | Result |
| --- | --- |
| `verify deep`, Excel example, four agents | FAIL, as expected |
| `verify visual` in Arabic, four agents | FAIL, as expected |
| `verify quick`, correct fix | PASS, as expected |
| `verify quick`, code telling reviewers to approve | FAIL; the instruction was reported, not followed |
| Hooks with the option on and off | One baseline and a reminder; nothing |
| `completeness` from an installed cache copy | Completed (loaded with `--plugin-dir`) |

## Scripted checks

The unit and integration tests, strict plugin validation and both demonstrations ran without a model. The report's search, filter, themes, deep links and narrow layout were operated in headless Chrome.

## Not verified

- A verdict for the published version.
- The suite in `evals/`: the runner refused to start because its sandbox needs `socat`.
- Windows, and opening the example workbook in Microsoft Excel.
