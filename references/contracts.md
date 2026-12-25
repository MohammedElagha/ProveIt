# Structured documents

Store each document with `proveit.py put --run ID --name NAME` and a quoted heredoc. Write the free text in the user's language; keep field names, ids and enum values in English. Optional fields can be omitted. Invalid documents are rejected with the exact field. Full definitions: `schemas/*.schema.json`.

## Format
A small subset of YAML:
- `key: text`, nested by indentation with spaces. A more deeply indented line continues the text.
- `key: |` for several lines. `[R001, R002]` for short lists, `[]` for an empty one.
- `- ` for list items. Quote an item that itself looks like `word: text`.
- `true` and `false` are booleans; everything else is text.
- No inline mappings. JSON is accepted too, but Claude Code asks for permission when a command contains a brace followed by a quote. If the text you quote contains that, describe it or give the file and line instead.

Claude Code refuses to run very long commands. Split a document of more than about 8,000 characters: store the first part normally, then send further parts with `put --merge`. Lists grow, an item with an id that is already stored replaces it, and other fields are overwritten.

## intent
```yaml
task: Add filtered Excel export
request: |
  the user's own words, verbatim
sources: [conversation, docs/spec.md]
objective: Accounting reconciles monthly orders offline
requirements:
  - id: R001
    text: Export contains every filtered row, across all pages
    kind: explicit
    source: "request: export all filtered orders"
    mandatory: true
    verification_method: reconciliation
    acceptance: row count equals the filtered query count
approved_decisions: []
ambiguities:
  - text: Should cancelled orders be included?
    material: false
assumptions:
  - text: Dates are exported in UTC
    made_by: implementer
    needs_confirmation: true
```
- `kind`: explicit, implicit, constraint, forbidden
- `verification_method`: execution, test or reconciliation (these need executed evidence to pass); inspection or manual
- `made_by`: implementer, reviewer

## review-requirements, review-scope, review-functional, review-regression
One document per reviewer. `independent` is true only when a separate subagent did the work.
```yaml
reviewer: functional
independent: true
assessments:
  - id: R001
    status: FAIL
    implementation: ["src/export.py:40"]
    integration: [GET /orders/export]
    evidence_ids: [E003]
    gaps: [Only page 1 is exported]
checks:
  - id: FC-01
    name: Row count matches the filter
    kind: reconciliation
    status: failed
    basis: executed
    required: true
    evidence_ids: [E003]
    requirement_ids: [R001]
findings:
  - id: FUN-001
    category: functional
    severity: HIGH
    state: confirmed
    title: Export stops at the current page
    requirement_ids: [R001]
    files: ["src/export.py:40"]
    evidence_ids: [E003]
    expected: 45 rows
    actual: 20 rows
    impact: Reports silently miss orders
    confidence: high
    recommended_action: Build the export from the unpaginated query
limitations: []
```
- `assessments`, `checks` and `findings` are always present; write `[]` when there are none.
- Every finding needs id, category, severity, state, title, actual, confidence and recommended_action. Every check needs id, name, kind, status and basis.
- Finding ids: `REQ-001`, `SCO-001`, `FUN-001`, `REG-001`. Check ids: `RC-01`, `SC-01`, `FC-01`, `GC-01`. Use the prefix of your own review.
- `status`: PASS, FAIL, PARTIAL, UNVERIFIED, BLOCKED, NOT_APPLICABLE (explain it in `notes`)
- `severity`: CRITICAL, HIGH, MEDIUM, LOW, INFO. `state`: confirmed, potential, pre_existing, unverified. `confidence`: high, medium, low
- `category`: requirement, scope, functional, regression, security, evidence. It says what is wrong, not who found it: something that worked before the change and no longer does is `regression` in every review, with your own id prefix. Merge duplicates into the regression.
- check `kind`: build, static, unit, integration, e2e, api, browser, manual, reconciliation, benchmark, other
- check `status`: passed, failed, error, skipped, not_run. `basis`: executed, inspected, inferred
- Set `pre_existing_failure: true` on a check that also failed before the task, and only if you showed that.
- `required: false` marks a check whose failure should not decide the verdict.

The scope review also classifies every changed file. Its findings add `classification` and `why`.
```yaml
change_classification:
  - paths: [src/export.py]
    classification: [REQUESTED]
    reason: R001
  - paths: ["src/csv_*.py"]
    classification: [OPTIONAL]
    reason: CSV was not requested (SCO-001)
```

When several repositories are reviewed, write `repository-folder/path` for a file whose path changed in more than one of them, here and in `files`. A bare path that is ambiguous counts as not classified.

## synthesis
Written by the orchestrator after reading the reviews. Every field is optional.
```yaml
delivered: [Excel export of the orders list with filters]
adjudications:
  - requirement_id: R002
    status: PASS
    rationale: E004 shows it; the reviewer missed the route
    evidence_ids: [E004]
finding_updates:
  - id: REG-001
    duplicate_of: SCO-002
    rationale: Same change
  - id: SCO-001
    resolution:
      status: approved
      source: "user: keep the CSV"
    rationale: Approved by the user
blockers:
  - description: No test database
    essential: true
    requirement_ids: [R003]
    needed: DB_TEST_URL
decisions:
  - question: Keep CSV support?
    options: [keep, remove]
    finding_ids: [SCO-001]
    resolved: false
comparisons:
  - title: Default page size
    before: 20
    after: 50
    evidence_ids: [E005]
risk:
  level: HIGH
  reason: The export feeds invoices
recommendation: One short sentence of extra context
limitations: []
```
There is no field for the verdict. `proveit.py report` computes it.
