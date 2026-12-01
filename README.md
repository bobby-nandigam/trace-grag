# TRACE-GRAG

**Test-Guided Repository Analysis and Graph-based Evidence Retrieval for Software Engineering Agents**

Repository-level bug localization and patch generation for resource-constrained,
locally-deployed **Gemma 4 (E2B/E4B)** software-engineering agents. TRACE-GRAG builds
a structured code graph of a repository, ranks evidence with lexical + semantic +
**test** + graph signals, and selects a token-budgeted connected subgraph as agent
context.

> Built to run on a 16 GB Apple-Silicon Mac. Results are reported honestly, including
> negative and inconclusive findings — see [`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md).

This repository serves **both** competition tracks:

- **Paper Track** — the research pipeline, experiments, and writeup (repository root,
  `papers/`, `docs/`, `src/`).
- **Prediction Track** — a ready-to-submit **Google ADK agent** under
  [`submission/`](submission/) that drives the competition harness tools. See
  [`submission/README.md`](submission/README.md).

## Prediction-track submission (competition entry)

```bash
# Validate the ADK submission structure (one allowed Gemma 4 model, includes/skills resolve)
python scripts/package_submission.py --check-only

# Ship TODAY on the base model (strips optional, untrained LoRA references) → submission.zip
python scripts/package_submission.py --ship-base

# OR, after training the LoRA adapters (see training/), package with adapters
python scripts/package_submission.py
```

The agent (`submission/agent.yaml`) targets **Gemma 4 E2B** — eligible for the main
leaderboard *and* the $10K small-model bonus — and encodes TRACE-GRAG's method as a system
prompt + `repo_navigation` skill + read-only `code_analyzer` sub-agent over the harness
tools (`search_similar_code`, `get_code_neighbors`, `get_code_subgraph`, `run_command`,
`read_file`, `edit_file`, `submit_patch`, …). LoRA adapters are **optional**; the
[`training/`](training/) kit builds and trains them.

> ⚠️ Confirm the ADK field surfaces (`agent_tool` syntax, `skills`/`eval_config.yaml`
> keys) against `HARNESS_README.md` in the competition dataset before final upload — see
> [`submission/README.md`](submission/README.md).

## Install

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e .            # core
pip install -e ".[eval]"    # pandas/sklearn/matplotlib for analysis
```

## Quickstart — index a repo and localize an issue

```bash
# 1. Build the benchmark manifest from SWE-bench Lite (24 pinned tasks, 10 repos)
python scripts/build_manifest.py

# 2. Run bug localization (Tier A) on two small repos
python scripts/run_localization.py --repos psf/requests pallets/flask

# 3. Aggregate with bootstrap confidence intervals
python scripts/evaluate.py
```

Try the graph on the bundled synthetic fixture (no download needed):

```python
from trace_grag import PythonParser, RepoGraph
nodes, edges = PythonParser("data/sample/minirepo", repo_name="minirepo").parse()
g = RepoGraph("minirepo"); g.add_nodes(nodes); g.add_edges(edges)
print(g.stats())                       # node/edge counts by type
print(g.search_symbols("divide"))      # symbol search (an agent tool)
```

## Status

| Component | State |
|---|---|
| Code graph (6 node + 6 edge types, provenance + confidence) | ✅ |
| Disk-safe repo snapshots | ✅ |
| BM25 (E1) + static graph (E3) retrieval | ✅ |
| Localization metrics (Recall/hit@k, MRR, bootstrap CIs) | ✅ |
| Semantic retrieval (E2, `nomic-embed-text` + batched/truncated embedding) | ✅ |
| Gemma 4 E2B localization agent (retrieval → model pick, 24 tasks) | ✅ |
| Test-guided (E4), combined ranker, compression (E5) | ⏳ (research pipeline); encoded in the ADK agent prompt/skill ✅ |
| Multi-turn repair loop + Tier-B execution pilot | ⏳ (research pipeline); encoded in the ADK agent prompt ✅ |
| **Prediction-track ADK submission** (`agent.yaml`, skill, sub-agent, packaging + validator) | ✅ |
| **LoRA training kit** (SFT builder + QLoRA trainer, E2B) | ✅ (optional adapters) |
| `trace-grag` CLI (`version`/`graph`/`search`) | ✅ |

## Design

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — pipeline and schema
- [`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md) — results (with CIs)
- [`docs/EXISTING_GRAG_AUDIT.md`](docs/EXISTING_GRAG_AUDIT.md) — relation to the prior GRAG project
- [`docs/LIMITATIONS.md`](docs/LIMITATIONS.md) — hardware constraints and honest scope

## License

Apache-2.0.
