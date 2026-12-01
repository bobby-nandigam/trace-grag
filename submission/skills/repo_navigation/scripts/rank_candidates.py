#!/usr/bin/env python3
"""Rank candidate symbols by the TRACE-GRAG fused localization score.

Reads a JSON array of candidates on stdin and prints them ranked, highest first.
Pure standard library so it runs anywhere in the sandbox with no dependencies.

Fused score (normalized per signal, then weighted):

    S(v) = w_test * test + w_exact * exact + w_graph * graph + w_sem * semantic

Test-traceback and exact-symbol evidence dominate because, empirically, recall from
those signals is what gates a small model's ability to localize and fix a bug; graph
proximity and semantic similarity refine the ranking but do not override hard evidence.

Input: a JSON array of objects. Recognized (all optional except `symbol`):
    {
      "symbol": "pkg.mod.func",          # required: qualified name
      "file": "pkg/mod.py",              # optional
      "lines": [120, 145],               # optional [start, end]
      "test_frames": 2,                  # # of failing-test stack frames hitting this symbol
      "exact_match": true,               # name/message matches the issue verbatim
      "graph_hops": 1,                   # graph distance to a strong seed (0 = is a seed)
      "semantic": 0.73,                  # retriever similarity in [0,1]
      "lexical": 4.1                     # raw lexical score (e.g. BM25); optional
    }

Usage:
    echo '[{"symbol":"a.b","test_frames":1,"exact_match":true}]' | python3 rank_candidates.py
    python3 rank_candidates.py < candidates.json
"""
from __future__ import annotations

import json
import sys

# Weights: test-traceback and exact-match evidence are weighted highest by design.
W_TEST, W_EXACT, W_GRAPH, W_SEM = 0.40, 0.30, 0.20, 0.10


def _norm(values: list[float]) -> list[float]:
    """Min-max normalize to [0,1]; constant or empty -> zeros."""
    if not values:
        return []
    lo, hi = min(values), max(values)
    if hi <= lo:
        return [0.0 for _ in values]
    return [(v - lo) / (hi - lo) for v in values]


def rank(cands: list[dict]) -> list[dict]:
    if not cands:
        return []
    # test: more frames hitting a symbol => stronger. graph: nearer a seed => stronger
    # (invert hops). semantic + lexical: fold lexical into the semantic channel if present.
    def _num(c: dict, key: str, default: float) -> float:
        # NOTE: do not use `c.get(key) or default` — a legitimate 0 (e.g. graph_hops=0
        # for a seed symbol, the strongest graph signal) is falsy and would be dropped.
        v = c.get(key)
        return float(default if v is None else v)

    test_raw = [_num(c, "test_frames", 0) for c in cands]
    graph_raw = [1.0 / (1.0 + _num(c, "graph_hops", 99)) for c in cands]
    sem_raw = [_num(c, "semantic", 0.0) for c in cands]
    lex_raw = [_num(c, "lexical", 0.0) for c in cands]

    test_n = _norm(test_raw)
    graph_n = _norm(graph_raw)
    # Combine semantic and lexical into one supporting channel (mean of what's present).
    sem_n = _norm(sem_raw)
    lex_n = _norm(lex_raw)
    sup_n = [(s + l) / 2.0 for s, l in zip(sem_n, lex_n)]

    out = []
    for i, c in enumerate(cands):
        exact = 1.0 if c.get("exact_match") else 0.0
        score = (
            W_TEST * test_n[i]
            + W_EXACT * exact
            + W_GRAPH * graph_n[i]
            + W_SEM * sup_n[i]
        )
        item = dict(c)
        item["_score"] = round(score, 4)
        item["_signals"] = {
            "test": round(test_n[i], 3),
            "exact": exact,
            "graph": round(graph_n[i], 3),
            "support": round(sup_n[i], 3),
        }
        out.append(item)
    out.sort(key=lambda x: x["_score"], reverse=True)
    return out


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError as e:
        print(f"error: stdin is not valid JSON: {e}", file=sys.stderr)
        return 2
    if not isinstance(data, list):
        print("error: expected a JSON array of candidate objects", file=sys.stderr)
        return 2

    ranked = rank(data)
    if not ranked:
        print("(no candidates)")
        return 0

    print(f"# {len(ranked)} candidates ranked by TRACE-GRAG fused score\n")
    for i, c in enumerate(ranked, 1):
        loc = c.get("file", "?")
        if isinstance(c.get("lines"), (list, tuple)) and len(c["lines"]) == 2:
            loc += f":{c['lines'][0]}-{c['lines'][1]}"
        sig = c["_signals"]
        print(
            f"{i:>2}. {c.get('symbol','?'):<45} score={c['_score']:.3f}  "
            f"[test={sig['test']} exact={sig['exact']} graph={sig['graph']} "
            f"support={sig['support']}]  {loc}"
        )
    print(f"\nMost suspect: {ranked[0].get('symbol','?')}  (score {ranked[0]['_score']:.3f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
