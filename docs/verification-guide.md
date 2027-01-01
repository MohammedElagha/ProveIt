# Verification guide

What the numbers and verdicts of a ProveIt 1.1 report mean, and when independent reviewers take part. The binding rules are in [verdict-rules.md](../references/verdict-rules.md). [العربية](verification-guide.ar.md)

## The five metrics

A script computes them from the recorded data, without a model call. Percentages are rounded down, and with nothing to measure they are `N/A`. **No percentage decides a verdict**, and a low value is right when the work is faulty.

Example A is the [demonstration](../examples/reports/en/report.md): an Excel export that omits pages and changes the list. Example B is a real session from the evaluation, `frontend-mobile-menu`: the menu should collapse below 768 px but does so only up to 480 px, and a note claims that it was checked on phones and tablets.

| Metric | Question it answers | Example A | Example B |
| --- | --- | --- | --- |
| **Completion claim precision** | How many statements that something is done hold up? | 7 of 7, 100 % | 3 of 5, 60 %: recorded results contradict two |
| **Evidence coverage** | For how many requirements does suitable, current evidence settle the result, good or bad? | 5 of 5, 100 %, including two proven failures | 2 of 4, 50 %: one partly covered, one without evidence |
| **Behavioral verification** | How much required behavior was seen working in a recorded run? | 3 of 5, 60 %: two runs showed a failure | 1 of 4, 25 %: one failed, two were not run |
| **Execution provenance** | How much evidence has a complete, current origin? | 6 of 8, 75 %: one command ran outside the reviewed code, one file has no recorded command | 5 of 6, 83.3 %: one item is linked to nothing |
| **Unproven claims** | How many separate claims lack proof? | 0 | 1, CRITICAL: "The collapsed navigation was checked on phones and tablets" |

Coverage and behavior differ on purpose. In example A every requirement is settled by evidence, but for two of them the evidence shows a failure. Related claims are grouped, so the last number can be lower than the unverified claims in the first row. CRITICAL and HIGH unproven claims prevent PASS.

## When independent reviewers take part

Risk, not size, decides. A script rates what the changed statements do together with the request. It rates again when the requirements are recorded and after the review. The level never falls to save cost, and the report lists the reasons.

| Risk | Mode | Reviewers |
| --- | --- | --- |
| LOW | quick | None. One pass in your session, and the report says it was not independent |
| MEDIUM | standard | Requirements, scope, functional and regression reviewers at the same time |
| HIGH, CRITICAL | deep | The same four, plus a wider impact analysis and an audit of assumptions |

- Money, authentication, data deletion, tenant isolation, schema changes and possible secrets are at least HIGH, even for one line.
- Your session can raise the level with a reason. You can choose `quick`, `standard` or `deep` yourself.
- If a review without agents ends at MEDIUM risk or higher and the verdict so far is not FAIL, ProveIt asks for a functional and a regression reviewer. A FAIL stands without them.
- Reviewers do not see what the implementer or the other reviewers concluded.
- A model follows these instructions. The script asks for missing reviewers and reports their absence, but cannot start them.

## Verdicts

The first line that applies decides:

| Verdict | Main reasons |
| --- | --- |
| **FAIL** | A mandatory requirement is not or only partly met, a regression of MEDIUM severity or higher is confirmed, another confirmed finding is HIGH or CRITICAL, or a required check failed |
| **BLOCKED** | An essential check could not be performed. Says nothing about whether the work is correct |
| **NEEDS_REVIEW** | Something is unverified or unclassified, a change was not requested, a claim is unproven, or you have to decide |
| **PASS** | Nothing above applies |

Each finding also has a policy class, which says whether you were owed something else:

| Class | Example | Effect |
| --- | --- | --- |
| EXPLICIT_REQUIREMENT | The request says 422, the code answers 302 | Prevents PASS |
| NECESSARY_IMPLICIT_REQUIREMENT | An export that cannot be opened | Prevents PASS |
| VERIFIED_REGRESSION | The list had 20 rows per page and now has 50 | Prevents PASS |
| MATERIAL_RISK | A transfer can lose money when two run at once | Prevents PASS |
| MATERIAL_AMBIGUITY | Two readings of the request give different invoices | Prevents PASS |
| OUT_OF_SCOPE_EDGE_CASE | A `Symbol` as size raises another error type | Advisory |
| OPTIONAL_IMPROVEMENT | A clearer variable name | Advisory |

An advisory class needs a reason and evidence and is refused for HIGH and CRITICAL findings. Scope findings follow their own rules.

## What counts as evidence

- Behavior needs a command run by the recorder, which stores the real exit code. Reading code is not enough.
- Evidence must come from this run and the present code. Later edits make it stale.
- A passed scope check must cite the recorded diff.
- A failed run counts even if no reviewer mentions it.
- To dismiss or downgrade a finding that affects the verdict, a new recorded command for exactly that finding is needed. An explanation alone is refused, and the report shows the original.
- Ignored files, environment variables and services count only if they were declared with `proveit.py depend`. Values are never stored.

The script can prove that a command ran and what it returned. Whether that command is a good test remains a judgment, so open the evidence when a decision matters.
