# Patch discipline

Your patch is scored PASS/FAIL: the issue's hidden tests are run against it. Two failure
modes lose points — not fixing the bug (`fail_to_pass` stays red) and breaking something
else (`pass_to_pass` goes red). Minimal, root-cause patches avoid both.

## Make the smallest correct change
- State the hypothesis before editing: *this symbol, these lines, this change, because …*.
- Fix the **root cause**, not the symptom. Patching the frame that raises often just moves
  the error; fixing the function that produced the bad state resolves it.
- Prefer editing existing code with `edit_file` over adding new code. Add a file with
  `write_file` only when the fix genuinely requires one.
- Match surrounding style, naming, and imports exactly. No drive-by reformatting, no
  renaming, no unrelated "improvements" — each is a chance to break a passing test.

## Never touch the tests
Do not edit test files, fixtures, or assertions to make a test pass. The graders run their
own hidden tests; editing visible tests cannot help and editing implementation wrongly to
satisfy a visible test can hurt. Fix the implementation.

## Verify with a bounded repair loop
1. Re-run the originally failing test(s) — they must pass now.
2. Run the **neighboring** tests in the same module/file to catch regressions you caused.
3. If something still fails, read the *new* traceback, refine the hypothesis, adjust the
   patch. Cap this at ~3–4 iterations.
4. If you are not converging, stop editing and re-localize (back to the playbook) — don't
   thrash on the wrong symbol.

## When to submit
- Tests green → `submit_patch` now.
- Budget nearly spent → submit your best coherent, verified-as-far-as-possible patch.
  A smaller patch that fixes part of the problem and keeps other tests green beats an
  ambitious rewrite that fails to apply or regresses the suite.
- Check `get_status` before deciding you have time for another iteration.

## Leave a clean tree
`submit_patch` captures `git diff HEAD` from `/workspace`. Make sure the diff is exactly
your fix: no stray debug prints, scratch files, or commented-out experiments.
