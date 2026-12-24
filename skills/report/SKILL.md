---
name: report
description: "Render an existing ProveIt run as a terminal summary, Markdown, interactive HTML or JSON, in English or Arabic. Use when the user wants the verification report again, in another format or language."
argument-hint: "[run id] [md|json|html] [en|ar]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" *) Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py *) Read Grep Glob
---

# ProveIt: report

Arguments: $ARGUMENTS

Use the run id from the arguments or from this conversation. If neither has one, list this repository's runs with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" runs` and take the newest one that has a report. Say which run you chose.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" report --run RUN_ID                 # terminal summary; writes report.html, report.md and report.json too
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" report --run RUN_ID --lang ar       # labels in Arabic, right-to-left HTML
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" report --run RUN_ID --format md     # print Markdown
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" report --run RUN_ID --format json   # print the full model
```

Show the output as printed and give the HTML path. All formats come from one model, and the verdict is recomputed by fixed rules every time (`ref verdict-rules`), so never edit a report or restate its verdict differently.

`--lang` changes the labels. Free text stays in the language in which the review was written. If the user wants that translated too, store translated `intent`, `review-*` and `synthesis` documents with the same ids, statuses and evidence, then render again.

If the report says the workspace changed after the review, tell the user the result may be outdated and offer a new `/proveit:verify`.
