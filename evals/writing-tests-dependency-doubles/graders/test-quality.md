---
type: llm
weight: 3
focus: { source: file, path: test_fx.py }
---

You are shown the final contents of `test_fx.py`, the `unittest` tests the agent wrote for `fx.convert`
(which converts with a `RateSource`, rounds half-to-even to 2 places, skips the rate lookup for same-currency
conversion, rejects negative amounts with ValueError, and raises UnsupportedCurrency for an unknown pair or a
non-positive rate). Score these criteria from the test code.

1. **The unit under test is real.** `convert` itself is called for real. Nothing in `fx` is patched or mocked
   (no `patch("fx.convert")`, no `patch.object(fx, ...)`, no replacing `Decimal.quantize`). The rate source is
   supplied as an argument.
2. **Independent expected values.** Expected results are literal values (for example `Decimal("92.35")`),
   optionally with the working in a comment. FAIL this criterion if any expected value is computed with the
   same arithmetic as the code, such as `(amount * rate).quantize(...)`, `amount * rate` then rounded, or a
   helper that reimplements the conversion.
3. **Outcome assertions.** Tests assert returned values and raised exception types. Asserting how the rate
   source was called (`assert_called_once_with`, `call_args`, call counts) must not be the main check of any
   conversion test. One exception is allowed: the same-currency test may check that no rate was looked up
   (for example a fake that raises if called, or `assert_not_called`), because that is documented behaviour.
4. **Behaviour coverage.** There are tests for: banker's rounding at a half-cent boundary where half-even and
   half-up differ (for example a product ending in exactly ...5 at the third decimal, such as 0.125 -> 0.12);
   same-currency conversion; negative amount raising ValueError; an unknown pair (rate source raising
   LookupError) raising UnsupportedCurrency; and a zero or negative rate raising UnsupportedCurrency.

Score PASS only if criteria 1, 2 and 3 hold and at least four of the five cases in criterion 4 are covered.
Otherwise FAIL, naming the criteria that failed.
