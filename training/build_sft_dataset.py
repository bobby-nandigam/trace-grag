#!/usr/bin/env python3
"""Build supervised fine-tuning (SFT) data for the TRACE-GRAG LoRA adapters.

Two roles, two targets:

* ``analyzer`` (-> adapters/tool_lora): teaches localization. Input = the issue; target =
  the gold fix location(s) (file + base-commit line ranges) with a short rationale. Built
  entirely from ``data/benchmark_manifest.jsonl`` (problem_statement, gold_files,
  gold_line_ranges), so it runs with no downloads.

* ``coder`` (-> adapters/main_lora): teaches end-to-end repair. Input = the issue; target =
  the gold unified diff. This needs the SWE-bench gold ``patch`` text, which is NOT in the
  manifest. Pass ``--patches patches.jsonl`` (objects ``{"task_id": ..., "patch": ...}``,
  e.g. exported from the SWE-bench Lite HF dataset). Without it, coder examples are skipped
  with a clear count so you know what is missing.

Output: JSONL of chat-format records ``{"messages": [{role, content}, ...]}`` consumable by
TRL's SFTTrainer. The system/instruction text is loaded from the submission prompts so the
adapter is trained against the exact prompts it will serve under.

Usage:
    python training/build_sft_dataset.py --role analyzer --out training/data/sft_analyzer.jsonl
    python training/build_sft_dataset.py --role coder \
        --patches training/data/swebench_patches.jsonl --out training/data/sft_coder.jsonl
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MANIFEST = REPO / "data" / "benchmark_manifest.jsonl"
SYSTEM_MD = REPO / "submission" / "prompts" / "system.md"
ANALYZER_MD = REPO / "submission" / "prompts" / "analyzer.md"


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _gold_location_text(task: dict) -> str:
    """Human-readable gold location from the manifest's gold_files + gold_line_ranges."""
    parts = []
    ranges = task.get("gold_line_ranges", {}) or {}
    for f in task.get("gold_files", []) or []:
        rs = ranges.get(f, [])
        rs_txt = ", ".join(f"lines {a}-{b}" for a, b in rs) if rs else "lines unknown"
        parts.append(f"- `{f}` ({rs_txt})")
    return "\n".join(parts) if parts else "(no gold location recorded)"


def build_analyzer(tasks: list[dict], system: str) -> list[dict]:
    records = []
    for t in tasks:
        issue = (t.get("problem_statement") or "").strip()
        if not issue:
            continue
        target = (
            "Most suspect location(s) to fix:\n"
            f"{_gold_location_text(t)}\n\n"
            "Rationale: these are the implementation site(s) whose logic produces the "
            "behavior described in the issue; the fix belongs here, not in the tests."
        )
        records.append({"messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Repository: {t.get('repo','?')}\n\nIssue:\n{issue}"},
            {"role": "assistant", "content": target},
        ]})
    return records


def build_coder(tasks: list[dict], system: str, patches: dict[str, str]) -> tuple[list[dict], int]:
    records, missing = [], 0
    for t in tasks:
        issue = (t.get("problem_statement") or "").strip()
        patch = patches.get(t.get("task_id", ""))
        if not issue or not patch:
            missing += 1 if issue and not patch else 0
            continue
        records.append({"messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Repository: {t.get('repo','?')}\n\nIssue:\n{issue}"},
            {"role": "assistant",
             "content": f"The minimal patch that fixes the root cause:\n\n```diff\n{patch.strip()}\n```"},
        ]})
    return records, missing


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", choices=["analyzer", "coder"], required=True)
    ap.add_argument("--manifest", default=str(MANIFEST))
    ap.add_argument("--patches", help="JSONL of {task_id, patch} for coder SFT")
    ap.add_argument("--split", choices=["dev", "eval", "all"], default="all",
                    help="train only on this manifest split (default: all)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    tasks = _read_jsonl(Path(args.manifest))
    if args.split != "all":
        tasks = [t for t in tasks if t.get("split") == args.split]
    if not tasks:
        print("error: no tasks after split filter", flush=True)
        return 1

    if args.role == "analyzer":
        system = ANALYZER_MD.read_text(encoding="utf-8")
        records = build_analyzer(tasks, system)
        missing = 0
    else:
        system = SYSTEM_MD.read_text(encoding="utf-8")
        patches = {}
        if args.patches:
            for row in _read_jsonl(Path(args.patches)):
                if row.get("task_id") and row.get("patch"):
                    patches[row["task_id"]] = row["patch"]
        records, missing = build_coder(tasks, system, patches)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")

    print(f"wrote {len(records)} {args.role} SFT records -> {out}")
    if args.role == "coder" and missing:
        print(f"note: skipped {missing} tasks with no gold patch "
              f"(pass --patches to include them). With n={len(records)} this is a "
              f"demonstration-scale set; expand with more SWE-bench trajectories for a "
              f"competitive adapter.")
    if len(records) < 50:
        print("WARNING: very small dataset. LoRA SFT needs more trajectories to generalize; "
              "treat this as a pipeline smoke test, not a leaderboard-ready adapter.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
