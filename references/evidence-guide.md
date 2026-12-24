# Evidence guide

Aim: the user can look at one or two real samples and believe the result without repeating the work. Two strong items beat ten logs.

| Task | Best evidence |
| --- | --- |
| UI | Real screenshots of the changed screen; before and after; narrow width |
| API | One real request and response per important case |
| Database | Sanitized query result; record before and after |
| File generation | The generated file itself, and a reconciliation with the source |
| Automation | Input, output and log of one controlled run |
| Bug fix | The failure reproduced, then the same steps succeeding |
| Performance | Numbers with environment, data size and run count |
| AI workflow | Inputs, actual outputs, expected outputs |

**Commands:** run them through `proveit_exec.py`. It records the command, exit code, duration, output and hash. Only this script can produce evidence marked "run by ProveIt".

**Files, screenshots and observations** made another way:
```
proveit.py evidence --run ID --title "Exported file" --type generated_file --status executed \
  --req R001 --file /tmp/x/orders.xlsx --input "status=paid" --expected "45 rows" --observed "45 rows" --outcome matched --synthetic
```
`--status executed` means the artifact came from really running the software in this review; it needs `--expected` and `--observed`. If you expect a command to fail, say so with `proveit_exec.py --expect-exit 1`, or the item counts as mismatched. Use `inspected` for code you read (put the relevant lines on standard input with `--text-stdin`), `illustrative` for mockups, and `not_executed` to record that something could not be shown.

Evidence types (these differ from check kinds and verification methods; use `comparison` for a reconciliation): test_output, command_output, api_response, query_result, generated_file, screenshot, recording, log, benchmark, comparison, code_inspection, model_output, other.

**Sensitive data.** Text is redacted automatically, on a best-effort basis. Images and binary files are not scanned: look at them first, and use synthetic data when a screen would show personal data. Files such as `.env` and private keys are refused.
