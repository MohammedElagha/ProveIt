---
name: baseline
description: "Record the state of a project before work starts, so ProveIt can later tell task changes from changes that were already there. Use before implementing a task, or to list, compare or delete recorded baselines."
argument-hint: "[capture|list|show|compare|delete] [id or task description]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" *) Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py *) Read Grep Glob
---

# ProveIt: baseline

Arguments: $ARGUMENTS

With no arguments, or with a task description, capture. Otherwise do what is named.

## Capture

Fill in what the user really said. Leave a field out if you do not know it. For several repositories, add one `--repo PATH` per repository; a folder that contains repositories also works.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" baseline capture --stdin --session "${CLAUDE_SESSION_ID}" <<'PROVEIT_DOC'
task: short title
request: |
  the user's request, verbatim
constraints:
  - limits the user stated
acceptance_criteria:
  - how the user will judge it
existing_behavior:
  - "GET /orders returns 20 per page (ran the route test)"
PROVEIT_DOC
```

Tell the user the baseline id, the branch and commit, how many files were already modified, and any limitation printed. Record `existing_behavior` only for things you ran or read just now, and only if it is cheap.

A baseline holds fingerprints, not copies of files. It never commits, stashes or changes anything, and it stays on this machine.

## Other actions

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" baseline list            # this repository; add --all for every repository
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" baseline show ID
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" baseline compare ID      # what changed since then, with attribution
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" baseline delete ID       # only when the user asks for it
```

In a comparison, `since_baseline` changed after the capture, `pre_existing` was already modified and is unchanged, and `mixed` was already modified and changed again. "Since the baseline" does not prove who made the change.
