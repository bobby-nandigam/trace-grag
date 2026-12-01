---
name: repo_navigation
description: >-
  Test-guided repository navigation and bug localization for Gemma-class SE agents.
  Turns a repository issue into a ranked, token-budgeted set of suspect symbols by
  fusing failing-test tracebacks, exact-symbol search, call-graph proximity, and
  semantic similarity — then guides a minimal, verified patch. Load this skill at the
  start of every task.
---

# repo_navigation

A compact operating manual for localizing and fixing a repository issue under tight
compute budget. It encodes the TRACE-GRAG method: **recall gates everything, so gather
four independent evidence signals, then narrow to a small connected subgraph before you
read, edit, and verify.**

## When to use what

| Situation | Move |
|---|---|
| A failing test is named or findable | Run it first (`scripts/test_focus.sh`) — tracebacks are the strongest localization signal |
| Issue names exact symbols / error strings | `grep -rn` for them via `run_command` |
| Lexical search misses, issue is behavioral | `search_similar_code(query=<issue summary>, k=10)` |
| You have strong seeds and need the real cause | `get_code_neighbors` on each seed; the defect is often a neighbor |
| You have 3–6 candidates and must choose | Hand them to the `code_analyzer` tool for a fused ranking |
| Signals are diffuse in a huge repo | Narrow with a more specific test, **not** more graph expansion |

## Scripts (run via `run_skill_script`, inside the sandbox, debited against budget)

- `scripts/test_focus.sh "<test target>"` — runs a single test with a short traceback and
  prints the ordered stack frames (file:line:function), innermost last, as localization
  seeds. Auto-detects pytest vs. unittest. If no target is given, it lists likely test
  files for the paths mentioned in the issue.
- `scripts/rank_candidates.py` — reads a JSON list of candidate symbols (with per-signal
  evidence) on stdin and prints them ranked by the TRACE-GRAG fused score
  `S = a*lexical + b*test + c*graph + d*semantic`, test and exact-match evidence weighted
  highest. Pure standard library. Use it to make ranking explicit and reproducible when
  you are not delegating to `code_analyzer`.

## Resources (read with `load_skill_resource`)

- `resources/localization_playbook.md` — the step-by-step localization procedure, the
  "cause is below the symptom" traceback rule, and the large-repo strategy.
- `resources/patch_discipline.md` — how to keep a patch minimal and regression-safe:
  never edit tests, smallest root-cause change, verify failing + neighboring tests, the
  bounded repair loop, and when to submit.

## The one rule to remember

You cannot fix what you never surface, and you cannot verify what you never run. Retrieve
widely, narrow decisively, patch minimally, **run the tests**, then `submit_patch`.
