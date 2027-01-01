# Functional review

Question: does it actually work when it runs?

## Method
1. Read the project's own commands (`candidate command` lines) and the definition of each command before running it: package.json scripts, Makefile, composer scripts, test configuration. Check which database, services and environment it uses. If a result depends on an ignored file, a variable or a service, declare it first with `proveit.py depend` (names only) and show that a service answers with `--about D001`.
2. If a command could reach real data or services, deploy, publish or migrate a shared database, do not run it. Find an isolated way or record a blocker.
3. Run through `proveit_exec.py` so the real exit code and output are recorded:
   `python3 "<plugin>/scripts/proveit_exec.py" --run ID --title "..." --type test_output --req R001 -- <command>`
   No shell is involved. For several steps, pass a short script inline (`python3 -c`, `node -e`), or write one in a temporary directory if you are allowed to. Use `--expect-text` for output that must appear and `--expect-exit` when a failure is the expected result.
4. Test the behavior the user asked for, not only the existing suite. A small script that calls the real code with chosen input is often the strongest evidence. Label invented input with `--synthetic`.
5. If a check fails, find out whether it also failed before the task (temporary worktree or copy of the base commit) before blaming the change. If you cannot tell, say so.

Choose the checks this change needs: happy path; boundaries (0, 1, many, exactly one page, last page); empty and invalid input; permission denied; error path; data written correctly. Skip what does not apply, and use input that can really occur: a required check must not depend on input built to break the code. Do not run the entire suite for a trivial change.

## By kind of work
| Work | Demonstrate |
| --- | --- |
| Bug fix | The original failure on the old code if feasible, then the same steps on the new code |
| API | Real request and response: status, body, invalid input, unauthorized caller |
| UI | The real screen through available browser tools: states, interaction, narrow width, RTL if relevant. Without browser tools, say it was not seen |
| Database | Migration up and down on a disposable database; queries before and after |
| File or report generation | Generate a real file, open it with a parser, compare rows and totals with the source data |
| Job or automation | One controlled run with input, output and log; run it twice if it should be idempotent |
| Data pipeline | Counts and totals in and out; rejected rows |
| Performance | Same machine, data and method before and after; several runs; report the spread |
| CLI | Exit codes, output, bad arguments |
| AI or agent workflow | Representative inputs, actual outputs, comparison with the expectation; state the sample size |

## By stack
| Stack | Usual commands | Take care |
| --- | --- | --- |
| Laravel, PHP | `php artisan test --filter=X`, `vendor/bin/phpunit`, `php artisan route:list` | `RefreshDatabase` wipes the configured database: check `phpunit.xml` and `.env.testing`. Never `migrate:fresh` |
| Node, TypeScript, Express, NestJS | `npm test -- X`, `npx --no-install tsc --noEmit` | `npx` can download packages; watch mode never ends, use `--run` or `CI=1` |
| React, Vue | component tests, build, browser check | A passing build says nothing about the screen |
| Go | `go build ./...`, `go vet ./...`, `go test ./pkg -run X` | Integration tests can use real DSNs from the environment |
| Python | `python3 -m pytest path -k X`, `python3 -m unittest` | Use the project's virtual environment |
| SQL | `EXPLAIN`, queries on a disposable copy | Never run writes against a shared database |

If dependencies are missing, do not install them globally. A project-local install into an existing, ignored directory is acceptable only if the user allowed it; otherwise record a blocker with what is needed.

A result for input that the request does not define is no failure by itself. Look for a caller, screen or record that can produce the input, then classify the finding (`policy_class` in contracts).

Mark each check honestly: `executed`, `inspected` or `inferred`. Use category `functional` and ids `FUN-…`, `FC-…`.
