# TRACE-GRAG — ADK submission (prediction track)

This directory is the **competition submission**: a Google ADK Agent Config that compiles
into an autonomous SWE agent and is packaged into `submission.zip`. It is the prediction-
track counterpart to the research in the repository root (code graph, retrieval study, and
the Paper-Track writeup), which is **not** part of the zip.

## What the agent does

TRACE-GRAG turns a repository issue into a verified patch under a strict compute budget:

1. **Gather four evidence signals** — failing-test tracebacks (highest signal), exact
   identifier/error-string search, call-graph neighbors, and semantic similarity.
2. **Rank + compress** to a small, connected set of suspect symbols (3–6), delegating the
   ranking to a read-only `code_analyzer` sub-agent.
3. **Patch minimally** at the root cause, never editing tests.
4. **Verify** by running the failing + neighboring tests in a bounded repair loop, then
   `submit_patch`.

The governing principle, taken from the study's measurements: **recall gates everything**
— surface the right code widely, then narrow decisively.

## Layout

```
submission/
├── agent.yaml                     # root LlmAgent (coder); model + tools + skill + sub-agent
├── eval_config.yaml               # optional per-task time budget
├── configs/sampling.yaml          # deterministic decoding (temp 0)
├── prompts/
│   ├── system.md                  # coder operating procedure (the strategy)
│   └── analyzer.md                # localization-specialist prompt
├── sub_agents/code_analyzer.yaml  # read-only localization AgentTool
├── adapters/
│   ├── main_lora/                 # optional coder LoRA (placeholder + README)
│   └── tool_lora/                 # optional analyzer LoRA (placeholder + README)
└── skills/repo_navigation/
    ├── SKILL.md
    ├── scripts/{test_focus.sh, rank_candidates.py}
    └── resources/{localization_playbook.md, patch_discipline.md}
```

## Model

`gemma-4-e2b-it-qat-w4a16-ct` — eligible for both the main leaderboard **and** the $10,000
small-model bonus prize, and the variant all of this project's empirical results are
measured on. To target raw pass-rate instead, change `model:` in **both** `agent.yaml` and
`sub_agents/code_analyzer.yaml` to `gemma-4-12b-it-qat-w4a16-ct` (or `-31b-`) and remove the
`adapter:` lines unless you retrain the LoRAs for that base. Every agent and sub-agent must
share one base model.

## Tools used (all harness-provided except the analyzer sub-agent)

`search_similar_code`, `get_code_neighbors`, `get_code_subgraph`, `run_command`,
`read_file`, `edit_file`, `write_file`, `get_status`, `submit_patch`, plus the
`code_analyzer` AgentTool. No code executes outside the sandbox.

## Package it

```bash
python ../scripts/package_submission.py        # validates structure, writes submission.zip
```

## ⚠️ Validate before you submit

The ADK field names here follow the official Agent Config guide and the competition's own
evaluation example. A few surfaces are **not** fully pinned by public docs and must be
checked against **`HARNESS_README.md` in the competition dataset** before final upload:

- the exact `agent_tool` YAML syntax (how a sub-agent is wrapped as a tool);
- whether `skills:` is referenced by name (as here) or by path;
- the exact `eval_config.yaml` keys;
- the `generate_content_config` field names (`temperature`, `top_p`, `max_output_tokens`).

If the harness README differs, adjust these files to match it — the strategy (prompts,
skill, ranking) is unaffected. Ship without the adapters if they are not trained in time.
