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
mkdir -p ~/.cache/proveit-eval
TMPDIR=~/.cache/proveit-eval claude plugin eval . --scaffold --allow-tools Bash --ablation none --runs 1
```

On Linux the runner needs `bubblewrap` and `socat`. `TMPDIR` must point outside `/tmp`: the runner makes `/tmp` read-only, and its workspace would be inside it. Folders that hold a `report.html` are hidden from the run as old results, so do not put one next to runtime files. The runner stops when the first turn ends, before background subagents report. That is why `excel-export` disables the `Agent` tool.

`evals/deterministic/` needs no model and also runs as part of the tests. `run.py` executes real commands in real repositories with scripted reviewers and compares the verdict and each metric with an outcome written next to the scenario. `claims.py` scores the claim patterns on labeled sentences; set G is the last one that was scored fresh. After a change to the patterns, write a new set and score it once. `bench.py` measures the recording overhead.

`evals/reliability/` measures verdicts on 31 projects with outcomes fixed in advance, using real sessions:

```bash
cd evals/reliability
python3 run.py check                  # prove the scenarios without a model
python3 run.py run --model sonnet     # resumes where it stopped
python3 run.py score
```

Add `--laravel DIR`, a fresh `composer create-project laravel/laravel` folder, to include the Laravel scenarios. Go must be on the `PATH`. Never change a scenario or its expected outcome because of a result; see [evaluation-results.md](docs/evaluation-results.md).

After changing reports, refresh the samples (delete the old folders first):

```bash
python3 examples/excel-export/run_demo.py --lang en --out examples/reports/en
python3 examples/excel-export/run_demo.py --lang ar --out examples/reports/ar
```
