# Requirements review

Question: is each requirement implemented, connected and usable?

For every requirement:
1. Find the implementation. Record `file:line` in `implementation`.
2. Trace it from the entry point a user or caller has (route, menu, command, job, event) to the effect, and back to the result they see. Record the joints in `integration`. A break anywhere in that chain is a gap.
3. Decide the status. PASS needs evidence that fits the `verification_method`. If you only read the code and the method needs execution, use UNVERIFIED and leave execution to the functional review.

Look for:
- Parts of the requirement that were skipped, and "all", "every" or "only" implemented for some cases.
- Code nobody calls; UI without a backend, or an endpoint without a caller.
- Missing registration: route, migration, config key, environment variable, permission, translation, queue worker, scheduled job, export.
- TODO, stubs, hardcoded sample responses, mocks outside tests, swallowed errors.
- Error handling the requirement implies.
- Documentation or UI text that promises something the code does not do.

PARTIAL means some of the requirement works and you can name what does not. FAIL means it is missing or wrong. For a `forbidden` requirement, search the complete change set, not only the obvious files.

Judge a requirement by input that a real caller, user or stored record can produce, including the boundaries the request implies. If it only breaks on input built to break it, such as a JavaScript Symbol passed as a number, the requirement still holds; report that as an advisory finding (`policy_class` in contracts). The same holds for input the request says nothing about: check who can produce it before you call it a violation. When you are not sure whether the input is realistic, treat it as realistic.

Use category `requirement` and ids `REQ-…`, `RC-…`.
