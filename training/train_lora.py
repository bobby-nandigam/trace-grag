#!/usr/bin/env python3
"""Train a PEFT LoRA adapter for a TRACE-GRAG agent on Gemma 4.

Produces an ``adapters/<name>/`` directory with ``adapter_config.json`` +
``adapter_model.safetensors`` — exactly the format the competition expects.

This is a standard QLoRA SFT setup (transformers + peft + trl). It targets the same base
family declared in the ADK config; the QAT-w4a16 competition checkpoints are inference
artifacts, so train the LoRA on the matching HF base (``--base``) and ship the adapter —
the harness applies it to its own quantized base.

Hardware: needs a CUDA GPU (Kaggle L4x4, Colab, etc.). ``--dry-run`` validates the dataset
and config without importing torch/transformers, so you can check the pipeline on a laptop.

Usage:
    # laptop: validate only
    python training/train_lora.py --config training/configs/lora.yaml \
        --role analyzer --data training/data/sft_analyzer.jsonl --dry-run

    # GPU: train and export the adapter into the submission tree
    python training/train_lora.py --config training/configs/lora.yaml \
        --role coder --data training/data/sft_coder.jsonl \
        --base google/gemma-4-e2b-it --output submission/adapters/main_lora
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_yaml(path: Path) -> dict:
    import yaml
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def count_records(data: Path) -> int:
    n = 0
    with data.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                json.loads(line)  # validate each line parses
                n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, help="LoRA/training hyperparameters (YAML)")
    ap.add_argument("--role", choices=["coder", "analyzer"], required=True)
    ap.add_argument("--data", required=True, help="SFT JSONL from build_sft_dataset.py")
    ap.add_argument("--base", default="google/gemma-4-e2b-it",
                    help="HF base model to attach the LoRA to (match the ADK base family)")
    ap.add_argument("--output", help="adapter output dir (e.g. submission/adapters/main_lora); required unless --dry-run")
    ap.add_argument("--dry-run", action="store_true", help="validate data+config, skip training")
    args = ap.parse_args()
    if not args.dry_run and not args.output:
        ap.error("--output is required unless --dry-run is set")

    cfg = load_yaml(Path(args.config))
    data = Path(args.data)
    if not data.is_file():
        print(f"error: dataset not found: {data} (run build_sft_dataset.py first)", file=sys.stderr)
        return 1

    n = count_records(data)
    lora = cfg.get("lora", {})
    train = cfg.get("train", {})
    print(f"role={args.role}  base={args.base}  examples={n}")
    print(f"lora: r={lora.get('r')} alpha={lora.get('alpha')} dropout={lora.get('dropout')} "
          f"targets={lora.get('target_modules')}")
    print(f"train: epochs={train.get('num_train_epochs')} lr={train.get('learning_rate')} "
          f"bsz={train.get('per_device_train_batch_size')} grad_accum={train.get('gradient_accumulation_steps')}")

    if args.dry_run:
        print("dry-run OK: dataset parses and config is well-formed. Run on a GPU to train.")
        return 0

    # --- Heavy imports deferred so --dry-run works without an ML stack installed. ---
    try:
        import torch
        from datasets import load_dataset
        from transformers import (AutoModelForCausalLM, AutoTokenizer,
                                   BitsAndBytesConfig)
        from peft import LoraConfig, get_peft_model
        from trl import SFTConfig, SFTTrainer
    except ImportError as e:
        print(f"error: training deps missing ({e}). pip install -r training/requirements.txt "
              f"on a CUDA machine.", file=sys.stderr)
        return 2

    tok = AutoTokenizer.from_pretrained(args.base)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    quant = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        args.base, quantization_config=quant, torch_dtype=torch.bfloat16, device_map="auto"
    )
    model = get_peft_model(model, LoraConfig(
        r=lora.get("r", 16),
        lora_alpha=lora.get("alpha", 32),
        lora_dropout=lora.get("dropout", 0.05),
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=lora.get("target_modules",
                                ["q_proj", "k_proj", "v_proj", "o_proj",
                                 "gate_proj", "up_proj", "down_proj"]),
    ))
    model.print_trainable_parameters()

    ds = load_dataset("json", data_files=str(data), split="train")

    def fmt(ex):
        return {"text": tok.apply_chat_template(ex["messages"], tokenize=False,
                                                add_generation_prompt=False)}

    ds = ds.map(fmt, remove_columns=ds.column_names)

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    trainer = SFTTrainer(
        model=model,
        train_dataset=ds,
        args=SFTConfig(
            output_dir=str(out / "_trainer"),
            num_train_epochs=train.get("num_train_epochs", 3),
            per_device_train_batch_size=train.get("per_device_train_batch_size", 1),
            gradient_accumulation_steps=train.get("gradient_accumulation_steps", 8),
            learning_rate=float(train.get("learning_rate", 2e-4)),
            lr_scheduler_type=train.get("lr_scheduler_type", "cosine"),
            warmup_ratio=train.get("warmup_ratio", 0.03),
            logging_steps=train.get("logging_steps", 5),
            bf16=True,
            max_length=train.get("max_seq_length", 4096),
            packing=False,
            report_to=[],
            seed=train.get("seed", 0),
        ),
    )
    trainer.train()
    # Save ONLY the adapter (adapter_config.json + adapter_model.safetensors).
    model.save_pretrained(str(out))
    tok.save_pretrained(str(out))
    print(f"saved LoRA adapter -> {out}")
    print("validate with: python scripts/package_submission.py --check-only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
