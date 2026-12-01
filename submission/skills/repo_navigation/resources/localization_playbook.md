# Localization playbook

The goal of localization is to produce a **small, high-recall set of suspect symbols** so
the model reads and reasons over the right code. Follow this order.

## 1. Mine the issue
Pull out: exception type + message, named symbols, referenced files/paths, and the
observed-vs-expected behavior. These are your search terms.

## 2. Run the failing test first (if you can find one)
Use `scripts/test_focus.sh "<target>"`. Read the traceback bottom-up.

**The cause is usually below the symptom.** The frame that raises the error is where the
bug *shows*; the bug itself is often in the function that called it with bad state, or in
a helper/base class it delegates to. Record every in-repo frame as a seed.

## 3. Search three more ways
- **Exact:** `grep -rn` the distinctive identifiers and error strings.
- **Semantic:** `search_similar_code(query=<1–3 sentence issue summary>, k=10)` — recovers
  behaviorally relevant code that doesn't share the issue's wording.
- **Graph:** `get_code_neighbors(node=<seed>)` for each strong seed. Inspect callers,
  callees, and dependencies — the defect frequently hides in a neighbor.

## 4. Fuse and choose
Hand the candidate set to the `code_analyzer` tool, or run `scripts/rank_candidates.py`.
Weighting, highest first: **test-traceback > exact-match > graph-proximity > semantic/lexical.**
Aim to commit to 3–6 symbols.

## 5. Compress to a connected subgraph
`get_code_subgraph(nodes=[...])` over your chosen symbols. Keep a symbol's neighbor only
if the subgraph shows a direct structural link to the suspected defect. `read_file` only
these line ranges. Small + connected beats large + scattered.

## Large-repository strategy
On big repos (tens of thousands of nodes) signals go diffuse and graph expansion alone
does **not** help — it adds candidates without adding recall. Narrow with **tests**: find
the most specific relevant test and run it to force the stack onto the real code path.
That single traceback is worth more than a wide graph sweep.

## Anti-patterns
- Reading dozens of files "to be safe" — this burns budget and dilutes focus.
- Trusting a symbol by name without reading it.
- Treating the symptom frame as the fix site without checking the frames below it.
- Expanding the graph again when tests would localize faster.
