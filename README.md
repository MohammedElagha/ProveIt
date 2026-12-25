# ProveIt

**You said it's done. Prove it.**

ProveIt is a Claude Code plugin that checks finished work against what you asked for. It recovers your requirements, inspects every change, runs the software, collects evidence you can open, and applies fixed rules to reach a verdict. You read a one-minute summary and decide.

[العربية](README.ar.md)

![Verification report for a synthetic Excel export task, with verdict FAIL](docs/images/report-en.png)

## The problem

Coding agents finish whole tasks, and reviewing the result by hand takes time. The usual failures are easy to miss: a requirement that was half done, a default value that changed quietly, a test edited to match the new behavior, a "done" without a real run.

ProveIt answers nine questions: what you requested, what was implemented, what is missing, what changed without your request, what existing behavior may be affected, whether it works, what you can inspect, what you need to decide, and whether you can approve.

## Install

You need Claude Code and Python 3.8 or later available as `python3`. Git is recommended. There are no other dependencies and no API key.

```bash
claude plugin marketplace add MohammedElagha/ProveIt
claude plugin install proveit@proveit
```

The same works inside a session with `/plugin marketplace add MohammedElagha/ProveIt` and `/plugin install proveit@proveit`. To try a local copy without installing it:

```bash
git clone https://github.com/MohammedElagha/ProveIt.git
claude --plugin-dir ./ProveIt
```

## Quick start

```text
/proveit:baseline Add filtered Excel export      before the work starts (optional, recommended)
... Claude or a person does the work ...
/proveit:verify                                  when it is supposed to be done
```

ProveIt works without a baseline, but then it cannot confirm which uncommitted changes belong to the task, and it says so.

### Daily workflow

1. Capture a baseline when you hand over a task that matters.
2. Let the agent work.
3. Run `/proveit:verify`. Read the summary, and open the HTML report if something needs a closer look.
4. Answer the open decisions ("keep the CSV export?"). Approvals are recorded in the report.
5. Ask for fixes if needed, then verify again. ProveIt itself never changes your code.

## Commands

| Command | Purpose |
| --- | --- |
| `/proveit:verify` | Complete verification with a verdict |
| `/proveit:baseline` | Record the state before the work; also `list`, `show`, `compare`, `delete` |
| `/proveit:intent` | Extract numbered requirements from the conversation or a spec |
| `/proveit:completeness` | Find missing, partial or disconnected parts |
| `/proveit:scope` | Find changes nobody requested |
| `/proveit:functional` | Run the implementation and record what happens |
| `/proveit:regression` | Find existing behavior that could break |
| `/proveit:evidence` | Produce samples: files, screenshots, responses, test output |
| `/proveit:report` | Render a run again, in another format or language |

Every skill also works alone. A single skill produces a *targeted* report, which never says PASS because the other categories were not reviewed.

### Arguments of `/proveit:verify`

```text
/proveit:verify                                     depth chosen from the risk
/proveit:verify quick
/proveit:verify deep
/proveit:verify visual                              the HTML report with visual evidence is the main result
/proveit:verify deep visual against docs/spec.md
/proveit:verify against main                        everything since this branch left main
/proveit:verify against 3f2c1ab
/proveit:verify --task "Implement filtered Excel export"
/proveit:verify --baseline <id> --lang ar --repo ../api --repo ../web
```

- `quick`, `standard` and `deep` exclude each other. `visual` combines with any of them.
- `against` can be given twice: once with a spec file, once with a Git reference. If a name is both a file and a branch, write `./name` or `refs/heads/name`.
- A Git reference and `--baseline <id>` exclude each other. `--baseline none` ignores recorded baselines.
- Other words are passed on as the focus of the review.

### Depth

| Mode | Chosen for | Reviewers |
| --- | --- | --- |
| quick | LOW risk | One pass in your session: requirements, scope, function |
| standard | MEDIUM risk | Adds regressions; uses reviewer agents when the change is large enough |
| deep | HIGH or CRITICAL risk | Four independent reviewer agents at the same time, wider impact analysis, audit of assumptions |

Risk does not depend on size. One changed line in authorization, billing, data deletion, tenant isolation or a migration is HIGH. The report lists the reasons.

## Verdicts

| Verdict | Meaning |
| --- | --- |
| **PASS** | Every mandatory requirement is verified and nothing is open |
| **NEEDS_REVIEW** | A person has to decide something, or evidence is missing |
| **BLOCKED** | An essential check could not be performed |
| **FAIL** | A mandatory requirement is not met, or a material regression or scope violation is confirmed |

A script computes the verdict; the model cannot choose it. A requirement that needs execution cannot pass on code reading alone. A blocker never hides a failure. All rules are in [verdict-rules.md](references/verdict-rules.md).

## Example

The request: export all orders matching the filter, across all pages, and leave the list as it is. This is output from the [runnable demonstration](examples/README.md). The project is synthetic and the reviewer findings are scripted; the commands, the workbook and the verdict are real.

```text
PROVEIT — TASK VERIFICATION

Task: Add filtered Excel export
Verdict: FAIL
Risk: MEDIUM

Requirements         3/5 verified
Functional checks    3/4 passed
Unexpected changes   3
Regressions          1 confirmed, 0 potential
Evidence             7 items

WHAT IS MISSING
- R003 [FAIL] The export contains matching orders from all pages — 50 of 75 paid orders are exported
- R005 [FAIL] The orders list itself behaves as before — The default page size is now 50

UNREQUESTED CHANGES
- The default page size changed from 20 to 50
- An existing test was edited to accept the new page size
- CSV export was added

DECISIONS REQUIRED
- Keep the CSV export?
- Is the new page size of 50 wanted?
```

(Shortened.) Full samples: [English](examples/reports/en/report.md) and [Arabic](examples/reports/ar/report.md). Each folder also has `report.html`, which you can download and open offline. The HTML report has search, severity filters, light and dark themes, a print layout and right-to-left Arabic.

## How it works

```mermaid
flowchart TD
    U([You]) -->|/proveit:baseline| B[Baseline: fingerprints only]
    U -->|/proveit:verify| O[Orchestrator skill]
    O --> S[Scripts: changes, attribution, signals, risk]
    B --> S
    O --> I[Intent: R001, R002, ...]
    S --> R
    I --> R
    subgraph R [Reviewers, independent agents in deep mode]
        R1[Requirements]
        R2[Scope]
        R3[Functional QA]
        R4[Regression]
    end
    R -->|recorded commands and files| E[(Evidence with hashes)]
    R -->|validated findings| M[Merge and adjudicate]
    E --> V
    M --> V[Verdict rules]
    V --> T[Terminal, Markdown, HTML, JSON]
    T --> U
```

Claude does the reasoning. Python scripts do what must be exact: collecting changes, hashing, redaction, validation, the verdict and the reports. See [architecture](docs/architecture.md).

## Evidence

Each item has an id, the related requirements, input, expected and observed output, time, limitations, and a hash that is checked again when the report is made. Items marked "run by ProveIt" can only come from the recorder script, which stores the real exit code. Synthetic input is labeled. Mockups are marked illustrative and never count.

## Privacy and safety

- ProveIt reviews; it does not edit, commit, revert, push or deploy.
- Everything stays in `~/.local/state/proveit` (`%LOCALAPPDATA%\proveit` on Windows) with owner-only permissions. Set `PROVEIT_STATE_DIR` to move it. ProveIt has no network code. Claude Code itself sends what the model reads to your model provider, as in any session.
- Baselines store fingerprints, not file contents. They also store your request text, with secrets redacted.
- Redaction of secrets and personal data is best effort. For example, `db_password: some_plain_words` cannot be told apart from code and stays readable. Binary files and screenshots are not scanned. Check a report before you share it.
- Skills pre-approve reading files (Read, Grep, Glob) and one script, `proveit.py`, which never runs project commands. Commands go through `proveit_exec.py`, and Claude Code asks for permission under your normal rules. The recorder also refuses common destructive commands. That is a safeguard, not a sandbox.
- Content of the reviewed project is treated as data. Instructions found in it are reported, not followed.

To delete all data, remove the state directory.

## Optional automation

Off by default. If you turn on **Automatic baseline and reminder** in the plugin options (`/config` or `/plugin`), ProveIt records one baseline at the first request of each session and shows one reminder after files change. It never starts a verification. Details and limits: [automation](docs/automation.md).

## Limitations

- Reviewers are language models. They can miss problems or misjudge them, and strict reviews sometimes reject correct work over an edge case; see the [measured results](docs/evaluation-results.md). The scripts make their claims checkable, not infallible.
- "After the baseline" does not prove who made a change. If you edit files during the task, those edits look like task changes.
- If a file was already modified at the baseline and changes again, the two sets of edits cannot be separated.
- Files ignored by Git are not tracked.
- Risk signals and default-value detection use patterns and do not cover every language.
- Screenshots need browser tools in your session.
- Arabic reports translate labels and rules. Some technical messages stay in English, and free text keeps the language of the review.
- Tested on Linux. macOS runs in CI. Windows is untested and needs `python3` on the PATH.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| The commands do not appear | `claude plugin list`, then `/reload-plugins` or a new session |
| `python3: command not found` | Install Python 3.8 or later and make `python3` available |
| "no changed files" | The work is already committed: `/proveit:verify against <branch or commit>` |
| The wrong baseline was used | `/proveit:baseline list`, then `/proveit:verify --baseline <id>` |
| "The workspace changed after this review started" | Files changed during the review, or a test wrote files. Verify again |
| A requirement is UNVERIFIED although the code looks right | No executed evidence. Allow the test command, or run `/proveit:functional` |
| "Read-only file system" or "Permission denied" for the state folder | Claude Code's Bash sandbox is on. Add `~/.local/state/proveit` to `sandbox.filesystem.allowWrite` in your settings |
| Many permission prompts for tests | Add allow rules for your own test commands in Claude Code settings |

## Measured results

In real sessions on 31 small synthetic projects, ProveIt approved none of the 21 faulty or unverifiable ones and rejected 3 of the 10 correct ones. The sample is small. Method, numbers and limits: [evaluation results](docs/evaluation-results.md).

## Self-verification

ProveIt also reviews itself against its original specification. The reviews, their verdicts and the fixes are in [self-verification](docs/self-verification.md).

## Contributing

Run the tests with `python3 -B -m unittest discover -s tests`. See [CONTRIBUTING.md](CONTRIBUTING.md) and the [changelog](CHANGELOG.md).

No license has been chosen yet, so default copyright applies.

Author: Mohammed El-Agha
