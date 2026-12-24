# ProveIt — Task verification

> **DEMONSTRATION DATA: the reviewed project is synthetic.**

| Task | Add filtered Excel export |
| --- | --- |
| **Verdict** | **FAIL** |
| Risk | MEDIUM |
| Mode | standard |
| Requirements | 3/5 verified |
| Functional checks | 3/4 passed |
| Unexpected changes | 3 |
| Regressions | 1 confirmed, 0 potential |
| Evidence | 7 items |
| Generated | 2026-12-24T15:07:59Z |

## Recommendation

Do not approve yet. A mandatory requirement or existing behavior is broken.

Fix the missing pages and restore the page size, then verify again.

## Executive summary

**What was requested?**

> Add an Excel export to the orders list. It must export all orders that match the active filter, across all pages. Customer names can be Arabic. Don't change how the list itself behaves.

**What was delivered?**

- Excel export of the orders list with the status filter
- Arabic customer names in the workbook

**What is missing?**

- R003 \[FAIL\] The export contains matching orders from all pages — 50 of 75 paid orders are exported
- R005 \[FAIL\] The orders list itself behaves as before — The default page size is now 50

**What changed unexpectedly?**

- The default page size changed from 20 to 50
- An existing test was edited to accept the new page size
- CSV export was added

**What was actually tested?**

- Project unit tests — passed
- Workbook columns, values and Arabic names — passed
- Filter is applied to the export — passed
- All filtered orders are exported — failed

**What needs my decision?**

- Keep the CSV export?
- Is the new page size of 50 wanted?


## Why this verdict

- FAIL — R003 is not satisfied: The export contains matching orders from all pages
- FAIL — R005 is not satisfied: The orders list itself behaves as before
- FAIL — FUN-001 HIGH: The export stops at the current page
- FAIL — REG-001 confirmed regression: The list returns 50 orders per page instead of 20
- FAIL — FC-04 failed: All filtered orders are exported
- NEEDS REVIEW — SCO-002 unrequested change: The default page size changed from 20 to 50
- NEEDS REVIEW — SCO-003 unrequested change: An existing test was edited to accept the new page size
- NEEDS REVIEW — SCO-001 unrequested change: CSV export was added
- NEEDS REVIEW — Keep the CSV export?
- NEEDS REVIEW — Is the new page size of 50 wanted?

## Verification matrix

| ID | Requirement | Status | Method | Evidence |
| --- | --- | --- | --- | --- |
| R001 | The orders list can be exported to a valid Excel file | **PASS** | execution | E001, E002 |
| R002 | The export respects the active filter | **PASS** | execution | E003 |
| R003 | The export contains matching orders from all pages | **FAIL** | reconciliation | E004 |
| R004 | Arabic customer names are readable in the file | **PASS** | execution | E002 |
| R005 | The orders list itself behaves as before | **FAIL** | execution | E006 |

### R001

- **Source:** Add an Excel export to the orders list
- **Implementation:** `orders/export.py:23`

### R002

- **Source:** orders that match the active filter
- **Implementation:** `orders/export.py:24`

### R003

- **Source:** export all orders … across all pages
- **Implementation:** `orders/export.py:24`
- **Gaps:** 50 of 75 paid orders are exported

### R004

- **Source:** Customer names can be Arabic
- **Implementation:** `orders/export.py:20`

### R005

- **Source:** Don't change how the list itself behaves
- **Implementation:** `orders/listing.py:3`
- **Gaps:** The default page size is now 50

## Findings

### FUN-001 — The export stops at the current page

HIGH · confirmed · functional

- **Expected:** 75 rows for the paid filter
- **Actual:** 50 rows; export\_xlsx reads one page from list\_orders
- **Impact:** Reports made from the file silently miss orders
- **Recommended action:** Build the export from filter\_orders instead of list\_orders
- **File:** `orders/export.py:24`
- **Related:** R003, E004

### REG-001 — The list returns 50 orders per page instead of 20

MEDIUM · confirmed · regression

- **Expected:** 20 rows
- **Actual:** 50 rows
- **Recommended action:** Restore the default page size
- **File:** `orders/listing.py:3`
- **Related:** R005, E005, E006

### SCO-002 — The default page size changed from 20 to 50

MEDIUM · confirmed · UNRELATED

- **Expected:** The list stays as it is
- **Actual:** DEFAULT\_PAGE\_SIZE is 50
- **Why it looks out of scope:** The request says not to change the list. The export does not need this value.
- **Impact:** Every list caller without a page size gets 50 rows
- **Recommended action:** Restore 20 unless the change is wanted
- **File:** `orders/listing.py:3`
- **Related:** R005, E005, E006

### SCO-003 — An existing test was edited to accept the new page size

MEDIUM · confirmed · DESTRUCTIVE

- **Expected:** The test keeps protecting the value 20
- **Actual:** The expected value was changed from 20 to 50
- **Why it looks out of scope:** The test would have caught the change.
- **Recommended action:** Restore the assertion together with the page size
- **File:** `tests/test_listing.py:13`

### SCO-001 — CSV export was added

LOW · confirmed · OPTIONAL

- **Expected:** Excel only
- **Actual:** New module orders/csv\_export.py
- **Why it looks out of scope:** The request names only Excel, and nothing uses the CSV module.
- **Recommended action:** Approve or remove CSV support
- **File:** `orders/csv_export.py`


## Test results

| ID | Check | Result | Basis | Evidence |
| --- | --- | --- | --- | --- |
| FC-01 | Project unit tests | passed | executed | E001 |
| FC-02 | Workbook columns, values and Arabic names | passed | executed | E002 |
| FC-03 | Filter is applied to the export | passed | executed | E003 |
| FC-04 | All filtered orders are exported | failed | executed | E004 |

## Before and after

|  | Before | After |
| --- | --- | --- |
| Orders per page in the list | 20 | 50 |
| Paid orders in the export | 75 expected | 50 exported |

## Evidence

### E001 — Unit tests of the project

- test output · run by ProveIt · executed · matched
- **Time:** 2026-12-24T15:07:58Z
- **Command:** `python3 -B -m unittest -v tests.test_listing tests.test_export`
- **Expected:** exit code 0
- [Open artifact](evidence/E001-output.txt)

**Observed**

```text
exit code 0
test_default_page_size (tests.test_listing.ListingTest) ... ok
test_filter_and_total (tests.test_listing.ListingTest) ... ok
test_creates_a_workbook (tests.test_export.ExportTest) ... ok

----------------------------------------------------------------------
Ran 3 tests in 0.002s

OK
```

### E002 — Workbook content compared with the source

- command output · run by ProveIt · executed · matched
- **Time:** 2026-12-24T15:07:58Z
- **Command:** `python3 -B /tmp/proveit-demo-5tpdzy0w/check_export.py content /tmp/proveit-demo-5tpdzy0w/orders.xlsx`
- **Expected:** exit code 0
- [Open artifact](evidence/E002-output.txt)

**Observed**

```text
exit code 0
columns: ['id', 'customer', 'status', 'total']
Arabic customers in the file: شركة النور, مؤسسة الأمل
OK
```

### E003 — Only filtered orders are exported

- command output · run by ProveIt · executed · matched
- **Time:** 2026-12-24T15:07:58Z
- **Command:** `python3 -B /tmp/proveit-demo-5tpdzy0w/check_export.py filter /tmp/proveit-demo-5tpdzy0w/orders.xlsx`
- **Expected:** exit code 0
- [Open artifact](evidence/E003-output.txt)

**Observed**

```text
exit code 0
statuses in the file: ['paid']
OK
```

### E004 — Exported rows compared with all filtered orders

- comparison · run by ProveIt · executed · mismatched
- **Time:** 2026-12-24T15:07:58Z
- **Command:** `python3 -B /tmp/proveit-demo-5tpdzy0w/check_export.py complete /tmp/proveit-demo-5tpdzy0w/orders.xlsx`
- **Expected:** exit code 0
- [Open artifact](evidence/E004-output.txt)

**Observed**

```text
exit code 1
paid orders in the source: 75
rows in the exported file: 50
MISMATCH
```

### E005 — List page size before the change

- command output · run by ProveIt · executed · matched
- **Time:** 2026-12-24T15:07:58Z
- **Command:** `python3 -B -c from orders.listing import list_orders; n = len(list_orders()['rows']); print('rows on page 1:', n); raise SystemExit(n != 20)`
- **Expected:** exit code 0
- [Open artifact](evidence/E005-output.txt)

**Observed**

```text
exit code 0
rows on page 1: 20
```

### E006 — List page size after the change

- command output · run by ProveIt · executed · mismatched
- **Time:** 2026-12-24T15:07:58Z
- **Command:** `python3 -B -c from orders.listing import list_orders; n = len(list_orders()['rows']); print('rows on page 1:', n); raise SystemExit(n != 20)`
- **Expected:** exit code 0
- [Open artifact](evidence/E006-output.txt)

**Observed**

```text
exit code 1
rows on page 1: 50
```

### E007 — Exported workbook

- generated file · captured by reviewer · executed · matched
- **Time:** 2026-12-24T15:07:58Z
- **Input:** status=paid
- **Expected:** an .xlsx workbook
- **Limitations:** Binary artifact: its content was not scanned for sensitive data.
- [Open artifact](evidence/E007-orders.xlsx)

**Observed**

```text
2043 bytes, opened by check_export.py
```


## File changes

`/tmp/proveit-demo-5tpdzy0w/orders-app`

| File | Change | Lines | Attribution | Classification |
| --- | --- | --- | --- | --- |
| `orders/csv_export.py` | added | +11 −0 | since baseline | OPTIONAL |
| `orders/export.py` | added | +30 −0 | since baseline | REQUESTED |
| `orders/listing.py` | modified | +1 −1 | since baseline | UNRELATED |
| `tests/test_export.py` | added | +18 −0 | since baseline | REQUIRED |
| `tests/test_listing.py` | modified | +1 −1 | since baseline | DESTRUCTIVE |

## Recommended actions

- Build the export from filter\_orders instead of list\_orders
- Restore the default page size
- Restore 20 unless the change is wanted
- Restore the assertion together with the page size
- Approve or remove CSV support

## Technical details

- Review process: Reviewed in the main session, without independent agents: requirements, scope, functional, regression
- Baseline: 20261224-150757-excel-export-ea808d (2026-12-24T15:07:57Z; most recent for this repository)
- Risk: expected values in existing tests changed (tests/test\_listing.py)
- Risk: existing configuration or default value changed (orders/listing.py)

---
Generated by ProveIt. The verdict follows fixed rules; the human reviewer decides.
