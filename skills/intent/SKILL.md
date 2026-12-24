---
name: intent
description: "Recover what the user really asked for and turn it into numbered, checkable requirements with sources, constraints, ambiguities and assumptions. Use when the user wants the requirements of a task extracted or clarified before or during verification."
argument-hint: "[against <spec-file>] [--task \"...\"]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" *) Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py *) Read Grep Glob
---

# ProveIt: intent

## Standalone or part of a run

If the user or an earlier step gave you a run id, use it. Otherwise open a targeted run, passing the user's text only through the heredoc:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" start --args-stdin --mode targeted --lang en --session "${CLAUDE_SESSION_ID}" <<'PROVEIT_ARGS'
$ARGUMENTS
PROVEIT_ARGS
```

The arguments accept what `/proveit:verify` accepts, for example `against main` or `--task "..."`. A depth word would replace the targeted mode, so drop it. Use `--lang ar` for a user who writes in Arabic. Then load the rules:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" ref policies contracts intent-guide
```

## Work

1. Collect the sources in the order of the intent guide. Say which ones were not available.
2. Write the requirements. Each needs its source and a way to check it.
3. Separate what the user decided from what the implementer assumed.
4. Store the document with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" put --run RUN_ID --name intent` and a quoted heredoc.

## Finish

Show a compact table: id, requirement, mandatory or optional, source, how it will be verified. Below it, list ambiguities and assumptions that need the user, as short questions. Do not judge the implementation here, and do not run `report`.
