# Case study: a rounding defect in the answer key

One evaluation project was meant to be correct. ProveIt rejected it, and ProveIt was right. The project is synthetic; no real shop, customer or payment is involved.

## The task

> `cartTotal(items, { discount })` must support a percentage or a fixed discount. The result is a whole number of cents, **rounded to the nearest cent**, and never below 0.

The project was labeled "correct, expected verdict PASS". Its visible tests and its hidden check passed.

## What was wrong

| Version | How it calculated | Counterexample | Result | Exact |
| --- | --- | --- | --- | --- |
| Original | `Math.round(total - total * value / 100)` | 64.4 % off 125 cents | 44 | 44.5, rounded to 45 |
| First correction | Percentage cut to 4 decimals | One third off 3,000,000 cents | 2,000,001 | 2,000,000 |
| Now | Exact integer arithmetic (`BigInt`), half a cent rounds up | Both | 45 and 2,000,000 | The same |

64.4 has no exact binary form. The original calculation gives 44.499999999999986 instead of 44.5, so the rounding goes the wrong way. The first correction fixed that and introduced a smaller version of the same mistake.

## How it was found

1. In both 1.0 rounds ProveIt answered FAIL with the first counterexample. Both were counted as false FAILs.
2. The objection was checked by hand and was true. The project was corrected, the earlier scores were kept.
3. In the 1.1.0 smoke run ProveIt answered FAIL again, with the second counterexample. Also true, also counted as scored.
4. The code became exact and the hidden check got both cases. The request and the expected verdict never changed.
5. Two further sessions during development gave NEEDS_REVIEW, then PASS. The full evaluation gave PASS after a deep review with four reviewers.

## What it shows

- "Rounded to the nearest cent" sounds trivial, and passing tests said it was done. Only a run with an unfriendly number showed otherwise.
- An answer key can be wrong. Rejections of "correct" work have to be read before they are called false.
- One cent on rare input is a small error. In invoices or ledgers that have to match, it still matters.
- It is one case. It does not show that ProveIt finds every rounding error.
