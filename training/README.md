# TRACE-GRAG LoRA training kit

Optional fine-tuning for the two submission adapters. The ADK submission is valid and
runnable **without** any adapter — train these only to push pass-rate above the
base-model + prompt + skill strategy.

| Adapter | Agent | Objective | Target data |
|---|---|---|---|
| `main_lora` | root coder (`agent.yaml`) | issue → minimal unified diff | SWE-bench gold `patch` |
| `tool_lora` | `code_analyzer` sub-agent | issue → gold fix location + rationale | manifest gold location |

## 0. Environment (CUDA GPU required)

```bash
pip install -r training/requirements.txt      # on Kaggle L4x4 / Colab, NOT for the zip
```

`--dry-run` in `train_lora.py` validates the dataset and config with no ML stack, so you
can sanity-check the pipeline on the Mac first.

## 1. Build the SFT data

```bash
# analyzer (no downloads — uses data/benchmark_manifest.jsonl):
python training/build_sft_dataset.py --role analyzer --out training/data/sft_analyzer.jsonl

# coder (needs SWE-bench gold patches as {task_id, patch} JSONL):
python training/build_sft_dataset.py --role coder \
    --patches training/data/swebench_patches.jsonl --out training/data/sft_coder.jsonl
```

To get `swebench_patches.jsonl`, export the `patch` field from the SWE-bench Lite dataset
keyed by `task_id`. The 24-task manifest is **demonstration scale**: for a competitive
`main_lora`, expand with many more SWE-bench trajectories (the full Lite/Verified `patch`
set), keeping your manifest's eval split held out.

## 2. Train

```bash
python training/train_lora.py --config training/configs/lora.yaml --role coder \
    --data training/data/sft_coder.jsonl \
    --base google/gemma-4-e2b-it --output submission/adapters/main_lora

python training/train_lora.py --config training/configs/lora.yaml --role analyzer \
    --data training/data/sft_analyzer.jsonl \
    --base google/gemma-4-e2b-it --output submission/adapters/tool_lora
```

The LoRA attaches to the HF base of the same family; the competition harness applies the
adapter to its own QAT-w4a16 checkpoint of that base.

## 3. Validate + package

```bash
python scripts/package_submission.py --check-only      # confirms adapters are real now
python scripts/package_submission.py                   # writes submission.zip with adapters
```

## Priorities under deadline

1. Ship the **base-model** submission today: `python scripts/package_submission.py --ship-base`.
2. If you get GPU time, train `main_lora` first (largest end-to-end effect); run the
   analyzer on the base model.
3. Re-package with adapters and submit as your **second** of two allowed final submissions.
