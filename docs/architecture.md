# Architecture

## Division of work

| Part | Role |
| --- | --- |
| `skills/` | Short instructions. `verify` coordinates; the other eight also work alone |
| `agents/` | Four reviewers with their own context. No edit tools |
| `references/` | Rules shared by skills and agents, loaded when needed with `proveit.py ref` |
| `schemas/` | Definitions of every structured document, enforced on input |
| `scripts/proveit.py` | Facts, storage, verdict, reports. Never runs project commands |
| `scripts/proveit_exec.py` | Runs one project command without a shell and records it |
| `templates/` | HTML, CSS and JavaScript of the report |
| `hooks/` | Opt-in automation |

## Decisions

**Two scripts instead of one.** Skills pre-approve `proveit.py` through `allowed-tools`, so routine steps need no prompts. If the same script could run arbitrary commands, that approval would bypass the user's permission rules. The recorder is therefore separate and never pre-approved.

**References through a command.** After installation the plugin lives in a cache directory outside the project. `${CLAUDE_PLUGIN_ROOT}` is replaced in skill and agent text, and the pre-approved `ref` command prints the document, so the path resolves everywhere without another permission prompt.

**Arguments through a quoted heredoc.** The user's text never becomes part of a shell command line.

**A YAML subset instead of JSON.** Claude Code does not pre-approve commands that contain a brace followed by a quote, so JSON in a heredoc causes a prompt each time, or a refusal in non-interactive use. `document.py` reads a small, strict subset of YAML without braces. JSON still works.

**The model cannot set a verdict.** There is no field for it. Reviewers submit claims with evidence ids, `verdict.py` lowers claims that the evidence does not support, and then applies the rules.

**One file per evidence item, created exclusively.** Parallel reviewers can record evidence without locks or a shared index.

**Fingerprints instead of copies.** A baseline stores hashes of modified and untracked files. Git already has the committed content. The cost is that two sets of edits in one dirty file cannot be separated.

**State outside the project.** Reviewing a project does not change it. The run stores an identity of the workspace, and the report warns if it changed in the meantime.

## Data

```text
~/.local/state/proveit/
├── baselines/<id>.json
├── sessions/<session>.json         only with automation
└── runs/<id>/
    ├── run.json, changes.json      facts collected at the start
    ├── intent.json                 requirements
    ├── review-<name>.json          one per reviewer
    ├── synthesis.json              adjudications, decisions, blockers
    ├── evidence/E001.json, E001-*  records and artifacts
    └── report.json, .md, .html, .txt
```

## Security of the HTML report

All text passes through one builder that escapes it. A Content Security Policy allows only the bundled script and style, by hash, and blocks network access. Artifacts are linked with relative, encoded paths; small images are embedded, and SVG is never rendered.

## Repositories with their own configuration

Git runs with external diff programs, text converters, file system monitors and hooks disabled, because a reviewed repository could define them. Git may still run a clean filter (for example Git LFS) that is defined in the repository's local `.git/config`, as any `git status` does; a clone does not bring one along. Symbolic links are recorded but never followed.
