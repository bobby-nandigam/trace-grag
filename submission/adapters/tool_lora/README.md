# tool_lora — localization-analyzer LoRA adapter (placeholder)

This directory holds the fine-tuned PEFT LoRA adapter for the **read-only localization
sub-agent** (`sub_agents/code_analyzer.yaml`, name `code_analyzer`). At submission time:

```
adapters/tool_lora/
├── adapter_config.json
└── adapter_model.safetensors
```

Produced by the training kit with the localization role (SFT on issue → ranked-symbol
targets, no patch tokens):

```bash
python training/train_lora.py --config training/configs/lora.yaml --role analyzer \
    --output submission/adapters/tool_lora
```

**Optional.** If not trained, delete the `adapter: tool_lora` line from
`sub_agents/code_analyzer.yaml` and this directory; the analyzer then runs on the base
model. It must be a LoRA for the **same base model** as the root agent.

If you only have time to train one adapter, train `main_lora` (the coder) — it has the
larger effect on end-to-end PASS/FAIL — and run the analyzer on the base model.
