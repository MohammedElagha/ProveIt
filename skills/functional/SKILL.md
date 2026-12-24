---
name: functional
description: "Run the implementation and show whether it really works: tests, real requests, generated files, edge cases, bug reproduction. Use when the user wants proof that something works, beyond reading the code."
argument-hint: "[against <spec|branch|commit>] [--task \"...\"]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" *) Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py *) Read Grep Glob
---

# ProveIt: functional

## Standalone or part of a run

If the user or an earlier step gave you a run id, use it. Otherwise open a targeted run, passing the user's text only through the heredoc:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" start --args-stdin --mode targeted --lang en --session "${CLAUDE_SESSION_ID}" <<'PROVEIT_ARGS'
$ARGUMENTS
PROVEIT_ARGS
```

The arguments accept what `/proveit:verify` accepts, for example `against main` or `--task "..."`. A depth word would replace the targeted mode, so drop it. Use `--lang ar` for a user who writes in Arabic. Then load the rules:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" ref policies contracts functional-review
```

If the run has no intent yet, record a short one first with `put --name intent` (`ref intent-guide`).

## Work

1. Read the definition of each candidate command before running it, and check which data and services it touches.
2. Choose the few checks that would reveal a real failure of this change.
3. Run them through the recorder. Claude Code asks for permission as it does for any command:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit_exec.py" --run RUN_ID --title "Export row count" --type test_output --req R001 -- python3 -m unittest tests.test_export
```

4. Record what you could not run and why. A missing environment for an essential check is a blocker, not a pass.
5. Store the result with `put --name review-functional` and `independent: false`.

## Finish

If this is a targeted run, render it with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" report --run RUN_ID` and show the result. A targeted report never says PASS, because the other categories were not reviewed. Inside a larger run, just return a short summary. Do not fix anything unless the user asks.
