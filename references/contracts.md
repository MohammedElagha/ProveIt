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
risk:
  level: HIGH
  reason: Runs against the live ledger
```
- `risk` is optional and only raises the computed risk (MEDIUM, HIGH, CRITICAL). Use it for a danger in the context that the changed lines do not show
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
    policy_class: EXPLICIT_REQUIREMENT
    policy_reason: The request says "all filtered orders"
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
- `policy_class` says what a finding means for the verdict, `policy_reason` why. Both are required for every finding, duplicates included; `put` rejects a review without them. Only category `scope` and state `pre_existing` go without, and `pre_existing` needs `evidence_ids` or `files` that show it. Choose by what you can show, not by the severity, and quote the request, contract, caller or earlier behavior in the reason:

| Class | When | Verdict |
| --- | --- | --- |
| EXPLICIT_REQUIREMENT | Violates something the request states, for input it covers | blocks |
| NECESSARY_IMPLICIT_REQUIREMENT | Violates something without which the request cannot work | blocks |
| VERIFIED_REGRESSION | Supported behavior (documented, tested, used by a caller, or inside the declared contract) worked before and no longer does | blocks |
| MATERIAL_RISK | You can name the path (caller, screen, stored record, external input) by which wrong results, money, security or data are affected | blocks |
| MATERIAL_AMBIGUITY | The request allows readings with materially different results, and neither it, the project nor an established convention decides | blocks |
| OUT_OF_SCOPE_EDGE_CASE | Only input or use that neither the request nor the earlier contract covers, and no path that produces it was found | advisory |
| OPTIONAL_IMPROVEMENT | Works as asked; this would be nicer | advisory |

  An advisory class is only accepted with evidence (`evidence_ids`; `files` is enough for LOW and INFO; a regression needs an executed run), never for HIGH or CRITICAL severity, nor at MEDIUM for security or a confirmed regression. State in the reason where you looked for callers and contracts. If a realistic path exists or you cannot rule it out, use MATERIAL_RISK. When evidence refutes a finding (state potential or unverified, severity LOW or INFO), its class lapses.
- `category`: requirement, scope, functional, regression, security, evidence. It says what is wrong, not who found it: something that worked before the change and no longer does is `regression` in every review, with your own id prefix. Merge duplicates into the regression.
- check `kind`: build, static, unit, integration, e2e, api, browser, manual, reconciliation, benchmark, other
- check `status`: passed, failed, error, skipped, not_run, not_applicable (scope check only, see below). `basis`: executed, inspected, inferred
- Set `pre_existing_failure: true` on a check that also failed before the task, and only if you showed that.
- One run, one assertion: record each run with `--req` only for the requirements it decides, and give different requirements different checks. A failed run or check for several requirements that does not show which one failed leaves the others UNVERIFIED
- `required: false` marks a check whose failure should not decide the verdict. Every other passed check needs `evidence_ids`, also when it was only inspected.

The scope review always contains at least one required check. If files changed, a passed one cites the recorded diff. Only if no file changed, it has `status: not_applicable`, `basis: inspected` and the reason in `notes`. The review also classifies every changed file. Its findings add `classification` and `why`.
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
claims:
  - text: Export works for all filters
    requirement_ids: [R001]
    evidence_ids: [E004]
    found_ids: [X001]
claim_dismissals:
  - id: X002
    rationale: Quotes the documentation of another tool
adjudications:
  - requirement_id: R002
    status: PASS
    rationale: E004 shows it; the reviewer missed the route
    evidence_ids: [E004]
finding_updates:
  - id: REG-001
    duplicate_of: SCO-002
    rationale: Same change
  - id: FUN-002
    severity: LOW
    evidence_ids: [E006]
    rationale: E006 shows that no caller passes such a value
  - id: REQ-002
    policy_class: OUT_OF_SCOPE_EDGE_CASE
    evidence_ids: [E007]
    rationale: E007 shows that no caller or stored record produces such a value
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
`decisions` are questions the verdict has to wait for, so list only unrequested changes and material ambiguities. A question only about advisory findings is shown as an advisory. A choice the implementer made within what was asked, and that satisfies every reasonable reading, belongs in `assumptions` with `needs_confirmation: false`.

There is no field for the verdict. `proveit.py report` computes it.

`claims` holds what the implementer said is complete, in their words. Leave it out if nothing was said. Both id lists are optional. The script decides whether a claim is verified, contradicted or unsupported. `show --reviews` lists statements the script found itself (`X001`): put their ids in `found_ids` of the claim that covers them, or dismiss them if they claim nothing about this work.

An adjudication that is better than what a reviewer found needs `evidence_ids`, recorded with `--req` for that requirement. To settle a failed run, also name it in the rationale. Lowering the severity or state of a finding, or making it advisory, needs evidence recorded with `proveit_exec.py --about FUN-002`. Without it the change is refused and the original counts. This also holds when a review is submitted again without a finding or with a milder one; after renumbering, set `duplicate_of`.
