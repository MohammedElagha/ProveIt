---
name: regression
description: "Analyze whether a change breaks existing behavior: callers, API consumers, stored data, permissions, configuration, performance. Use when the user asks what a change could break or whether existing features still work."
argument-hint: "[against <branch|commit>] [--baseline <id>]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" *) Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py *) Read Grep Glob
---

# ProveIt: regression

## Standalone or part of a run

If the user or an earlier step gave you a run id, use it. Otherwise open a targeted run, passing the user's text only through the heredoc:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" start --args-stdin --mode targeted --lang en --session "${CLAUDE_SESSION_ID}" <<'PROVEIT_ARGS'
$ARGUMENTS
PROVEIT_ARGS
```

The arguments accept what `/proveit:verify` accepts, for example `against main` or `--task "..."`. A depth word would replace the targeted mode, so drop it. Use `--lang ar` for a user who writes in Arabic. Then load the rules:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" ref policies contracts regression-review
```

If the run has no intent yet, record a short one first with `put --name intent` (`ref intent-guide`).

## Work

1. List what changed for existing callers, then search for those callers.
2. Compare before and after with the same input where feasible, using a temporary copy of the base revision and `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit_exec.py" --run RUN_ID --title "..." -- <command>`.
3. Mark each finding as confirmed, potential, pre_existing or unverified, by the table in the guide.
4. Store the result with `put --name review-regression` and `independent: false`.

## Finish

If this is a targeted run, render it with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" report --run RUN_ID` and show the result. A targeted report never says PASS, because the other categories were not reviewed. Inside a larger run, just return a short summary. Do not fix anything unless the user asks.
