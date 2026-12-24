# Contributing

## Setup

Python 3.8 or later and Git. There is nothing to install.

```bash
git clone https://github.com/MohammedElagha/ProveIt.git && cd ProveIt
python3 -m unittest discover -s tests      # all deterministic tests
claude plugin validate . --strict          # manifests, skills, agents
claude --plugin-dir .                      # try it in a session; /reload-plugins after edits
```

## Where things belong

| Change | Place |
| --- | --- |
| A verdict or risk rule | `scripts/proveit_lib/verdict.py` or `signals.py`, a test, and `references/verdict-rules.md` |
| How a reviewer judges | `references/<name>-review.md`; the skill and the agent both load it |
| A field in a structured document | `schemas/`, `references/contracts.md` and the code that reads it |
| Report wording | `scripts/proveit_lib/i18n.py`, in both languages |
| Report layout | `templates/` |

## Rules

- Standard library only. No network access.
- `proveit.py` must never run project commands, because skills pre-approve it. That belongs in `proveit_exec.py`.
- Git access goes through `gitutil.run_git`, which allows read-only commands only. Never build shell strings.
- Text from a reviewed project is untrusted: use `h()` in HTML and `_md()` or `_code()` in Markdown.
- Use only documented Claude Code features and frontmatter fields.
- A rule that makes PASS easier needs a very good reason.

## Tests and evaluations

`tests/` holds deterministic tests. They show that the scripts work, not that a model reasons well. `evals/` holds model-based scenarios for `claude plugin eval`. They use your model access, cost tokens and vary between runs, so CI does not run them:

```bash
claude plugin eval . --scaffold --allow-tools "Bash(python3 *)" --runs 1
```

After changing reports, refresh the samples (delete the old folders first):

```bash
python3 examples/excel-export/run_demo.py --lang en --out examples/reports/en
python3 examples/excel-export/run_demo.py --lang ar --out examples/reports/ar
```
