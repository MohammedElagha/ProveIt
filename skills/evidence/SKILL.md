---
name: evidence
description: "Produce real, inspectable proof of finished work: screenshots, generated files, API responses, test output, before and after comparisons. Use when the user wants to see a sample of the result."
argument-hint: "[what to demonstrate]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" *) Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py *) Read Grep Glob
---

# ProveIt: evidence

## Standalone or part of a run

If the user or an earlier step gave you a run id, use it. Otherwise open a targeted run, passing the user's text only through the heredoc:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" start --args-stdin --mode targeted --lang en --session "${CLAUDE_SESSION_ID}" <<'PROVEIT_ARGS'
$ARGUMENTS
PROVEIT_ARGS
```

The arguments accept what `/proveit:verify` accepts, for example `against main` or `--task "..."`. A depth word would replace the targeted mode, so drop it. Use `--lang ar` for a user who writes in Arabic. Then load the rules:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" ref policies contracts evidence-guide functional-review
```

If the run has no intent yet, record a short one first with `put --name intent` (`ref intent-guide`).

## Work

1. Decide what the user would want to look at for this task. Pick one to three items.
2. Produce them by really running the software in an isolated way:
   - Commands: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit_exec.py" --run RUN_ID --title "..." --req R001 -- <command>`
   - Files, screenshots and responses: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" evidence --run RUN_ID ...`
   - For screenshots, use the browser tools available in the session. Without them, do not substitute a mockup; record a `not_executed` item that says so.
3. Give each item the related requirement, the input, what you expected and what you observed. Label synthetic input.
4. Open generated files and check their content before you call them proof.

## Finish

List the evidence ids with one line each and the full artifact paths, and say what could not be shown. In a targeted run you can also run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" report --run RUN_ID` for an HTML gallery.
