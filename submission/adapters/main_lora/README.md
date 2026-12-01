# main_lora — coder-agent LoRA adapter (placeholder)

This directory is where the fine-tuned PEFT LoRA adapter for the **root coder agent**
(`agent.yaml`, name `trace_grag_coder`) is placed. At submission time it must contain:

```
adapters/main_lora/
├── adapter_config.json
└── adapter_model.safetensors
```

It is produced by the training kit in the repo root:

```bash
python training/build_sft_dataset.py        # build agentic SFT traces
python training/train_lora.py --config training/configs/lora.yaml --role coder \
    --output submission/adapters/main_lora
```

**The adapter is OPTIONAL.** If you do not finish training before the deadline, delete the
`adapter: main_lora` line from `agent.yaml` and this directory — the submission is valid
and will run on the base `gemma-4-e2b-it-qat-w4a16-ct` model with the system prompt +
`repo_navigation` skill strategy alone.

The adapter must be a LoRA for the **same base model** declared in `agent.yaml`.
