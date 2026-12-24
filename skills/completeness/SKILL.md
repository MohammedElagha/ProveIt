---
name: completeness
description: "Check whether every requirement is really implemented, connected and usable, and find missing or partial parts, stubs and dead code. Use when the user asks what is missing from an implementation or whether it covers the spec."
argument-hint: "[against <spec|branch|commit>] [--task \"...\"]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" *) Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py *) Read Grep Glob
---

# ProveIt: completeness

## Standalone or part of a run

If the user or an earlier step gave you a run id, use it. Otherwise open a targeted run, passing the user's text only through the heredoc:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" start --args-stdin --mode targeted --lang en --session "${CLAUDE_SESSION_ID}" <<'PROVEIT_ARGS'
$ARGUMENTS
PROVEIT_ARGS
```

The arguments accept what `/proveit:verify` accepts, for example `against main` or `--task "..."`. A depth word would replace the targeted mode, so drop it. Use `--lang ar` for a user who writes in Arabic. Then load the rules:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" ref policies contracts requirements-review
```

If the run has no intent yet, record a short one first with `put --name intent` (`ref intent-guide`).

## Work

Follow `requirements-review` for each requirement: find the implementation, trace it from entry point to effect, then assign a status. Read only the files on that path.

If a requirement needs execution to pass, run the smallest check that shows it (`ref functional-review`), or leave it UNVERIFIED. Record inspected code as evidence with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" evidence ... --type code_inspection --status inspected --text-stdin`.

Store the result with `put --name review-requirements` and `independent: false`, with one assessment per requirement.

## Finish

If this is a targeted run, render it with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" report --run RUN_ID` and show the result. A targeted report never says PASS, because the other categories were not reviewed. Inside a larger run, just return a short summary. Do not fix anything unless the user asks.
