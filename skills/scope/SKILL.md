---
name: scope
description: "Find changes nobody asked for: unrelated edits, changed defaults, removed behavior, weakened tests, new dependencies. Use when the user asks what else was changed or whether an implementation stayed in scope."
argument-hint: "[against <branch|commit>] [--baseline <id>] [--task \"...\"]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" *) Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py *) Read Grep Glob
---

# ProveIt: scope

## Standalone or part of a run

If the user or an earlier step gave you a run id, use it. Otherwise open a targeted run, passing the user's text only through the heredoc:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" start --args-stdin --mode targeted --lang en --session "${CLAUDE_SESSION_ID}" <<'PROVEIT_ARGS'
$ARGUMENTS
PROVEIT_ARGS
```

The arguments accept what `/proveit:verify` accepts, for example `against main` or `--task "..."`. A depth word would replace the targeted mode, so drop it. Use `--lang ar` for a user who writes in Arabic. Then load the rules:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" ref policies contracts scope-review
```

If the run has no intent yet, record a short one first with `put --name intent` (`ref intent-guide`).

## Work

1. Go through every changed file in the `start` output. Read the diffs with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" diff --run RUN_ID --record` and cite the evidence id it prints in your scope check.
2. Classify every file. Write a finding for each significant unexpected change.
3. Keep the user's earlier changes (`pre_existing`) out of the findings, and say when attribution is `mixed` or `uncertain`.
4. Store the result with `put --name review-scope` and `independent: false`.

## Finish

If this is a targeted run, render it with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" report --run RUN_ID` and show the result. A targeted report never says PASS, because the other categories were not reviewed. Inside a larger run, just return a short summary. Do not fix anything unless the user asks.
