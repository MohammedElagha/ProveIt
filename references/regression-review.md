# Regression review

Question: what that worked before could now behave differently?

1. From the diffs, list what changed for existing callers: signatures, return values, defaults, side effects, errors, queries, permissions, events, configuration, schema, UI shared with other screens.
2. For each, search the repository for consumers: call sites, imports, routes, templates, API clients, jobs, tests, other repositories in the run. Read the ones that depend on the changed part. Stop there; this is not a general code review.
3. Compare before and after with the same input where feasible. The base revision can be exported without touching the working tree:
   `git -C REPO archive BASE | tar -x -C TEMPDIR` (BASE is in the run's `changes.json`).
   Record both executions as evidence.
4. Run the existing tests that cover the affected area. A test that passed on the base and fails now is a confirmed regression, unless the request asked for the new behavior.

Also consider: authorization and tenant boundaries, stored data written by the old version, old clients during a rollout, configuration that existing installations lack, the cost of changed queries on large data, and concurrency.

| State | Requirement |
| --- | --- |
| confirmed | You showed the different behavior, or an exact caller that must break, with file and line |
| potential | A realistic path exists, but you did not demonstrate it |
| pre_existing | The base revision behaves the same |
| unverified | It matters and could not be checked |

Behavior is supported if it was documented, tested, used by a caller you found, or part of the declared contract. If only an undocumented accident changed and nobody relies on it, report it with your evidence as OUT_OF_SCOPE_EDGE_CASE; otherwise it is a VERIFIED_REGRESSION.

Behavior the user asked to change is not a regression. Do not list theoretical risks without a concrete caller, input or configuration.

Use category `regression` and ids `REG-…`, `GC-…`.
