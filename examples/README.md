# Examples

## Excel export

A synthetic orders project. The user asks for an Excel export of all filtered orders, across all pages, without changing the list. The implementation creates a valid workbook and respects the filter, but it exports only the current page, adds CSV support, raises the default page size from 20 to 50, and edits the test that would have caught that.

```bash
python3 examples/excel-export/run_demo.py             # English
python3 examples/excel-export/run_demo.py --lang ar   # Arabic
```

**Real:** the temporary Git repository, the baseline, change detection, risk, the executed checks, the workbook, hashes, verdict and reports.
**Scripted:** the reviewer findings in `review.en.json` and `review.ar.json`. They stand in for AI reviewers, so this example demonstrates the machinery, not the judgment of a model.

To see real reviewers work on it, copy `before/` to a new Git repository, commit, run `/proveit:baseline` with the request, copy `after/` over it, and run `/proveit:verify deep`. The same scenario is an evaluation in `evals/excel-export`.

Finished output: [reports/en](reports/en/report.md) and [reports/ar](reports/ar/report.md). Open `report.html` in a browser.
