#!/usr/bin/env python3
"""Validate the ADK submission tree and package it into submission.zip.

Checks the structural invariants the competition cares about before zipping, so you
catch problems locally instead of at upload:

  * agent.yaml exists at the submission root and parses as YAML;
  * the declared base model is one of the allowed Gemma 4 variants;
  * every agent/sub-agent shares that one base model (mixing is disallowed);
  * `!include` targets resolve relative to their including file and stay inside the tree;
  * referenced sub_agents/*.yaml and skills exist;
  * each skill directory has a SKILL.md with a `name:` in its YAML frontmatter;
  * any adapters/<name>/ either is a real PEFT adapter (adapter_config.json +
    adapter_model.safetensors) or is only a placeholder (README) AND is not referenced
    by an `adapter:` line — a dangling adapter reference is flagged.

Usage:
    python scripts/package_submission.py                 # validate + write submission.zip
    python scripts/package_submission.py --check-only     # validate only, no zip
    python scripts/package_submission.py --sub DIR --out OUT.zip
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

try:
    import yaml  # PyYAML
except ImportError:  # pragma: no cover
    print("error: PyYAML required (pip install pyyaml)", file=sys.stderr)
    raise SystemExit(2)

ALLOWED_MODELS = {
    "gemma-4-31b-it-qat-w4a16-ct",
    "gemma-4-12b-it-qat-w4a16-ct",
    "gemma-4-e4b-it-qat-w4a16-ct",
    "gemma-4-e2b-it-qat-w4a16-ct",
}

# !include is an ADK YAML tag; strip it so PyYAML can load the doc for structural checks.
_INCLUDE = re.compile(r"!include\s+(\S+)")


class Problem(Exception):
    pass


def _load_yaml_ignoring_includes(path: Path) -> tuple[dict, list[str]]:
    """Return (parsed_doc, include_targets). !include values become plain strings."""
    text = path.read_text(encoding="utf-8")
    includes = _INCLUDE.findall(text)
    stripped = _INCLUDE.sub(lambda m: f"'__include__:{m.group(1)}'", text)
    doc = yaml.safe_load(stripped) or {}
    return doc, includes


def _check_within(root: Path, target: Path, errors: list[str], ctx: str) -> None:
    try:
        target.resolve().relative_to(root.resolve())
    except ValueError:
        errors.append(f"{ctx}: path escapes submission root: {target}")


def validate(sub: Path) -> list[str]:
    errors: list[str] = []
    if not sub.is_dir():
        return [f"submission dir not found: {sub}"]

    agent_yaml = sub / "agent.yaml"
    if not agent_yaml.is_file():
        return [f"REQUIRED agent.yaml missing at {agent_yaml}"]

    agent_files = [agent_yaml, *sorted((sub / "sub_agents").glob("*.yaml"))] \
        if (sub / "sub_agents").is_dir() else [agent_yaml]

    models: set[str] = set()
    referenced_adapters: set[str] = set()

    for yf in agent_files:
        try:
            doc, includes = _load_yaml_ignoring_includes(yf)
        except yaml.YAMLError as e:
            errors.append(f"{yf.name}: invalid YAML: {e}")
            continue

        model = doc.get("model")
        if yf == agent_yaml and not model:
            errors.append("agent.yaml: no `model:` declared")
        if model:
            models.add(model)
            if model not in ALLOWED_MODELS:
                errors.append(
                    f"{yf.name}: model '{model}' is not an allowed Gemma 4 variant "
                    f"({', '.join(sorted(ALLOWED_MODELS))})"
                )
        if doc.get("adapter"):
            referenced_adapters.add(str(doc["adapter"]))

        # !include targets must resolve relative to THIS file's directory and stay inside.
        for inc in includes:
            tgt = (yf.parent / inc)
            _check_within(sub, tgt, errors, f"{yf.name} !include")
            if not tgt.is_file():
                errors.append(f"{yf.name}: !include target not found: {inc}")

        # sub_agents config_path references
        for ref in _iter_config_paths(doc):
            tgt = (yf.parent / ref)
            _check_within(sub, tgt, errors, f"{yf.name} config_path")
            if not tgt.is_file():
                errors.append(f"{yf.name}: sub-agent config_path not found: {ref}")

    if len(models) > 1:
        errors.append(
            f"multiple base models declared ({sorted(models)}); every agent and "
            f"sub-agent must share ONE base model"
        )

    # Skills: each referenced skill dir needs SKILL.md with a name in frontmatter.
    root_doc, _ = _load_yaml_ignoring_includes(agent_yaml)
    for skill in root_doc.get("skills", []) or []:
        sdir = sub / "skills" / str(skill)
        sfile = sdir / "SKILL.md"
        if not sfile.is_file():
            errors.append(f"skill '{skill}': SKILL.md missing at {sfile}")
            continue
        if not _frontmatter_name(sfile):
            errors.append(f"skill '{skill}': SKILL.md has no `name:` in YAML frontmatter")

    # Adapters: referenced ones must be real (not just a placeholder README).
    for name in referenced_adapters:
        adir = sub / "adapters" / name
        cfg = adir / "adapter_config.json"
        wts = adir / "adapter_model.safetensors"
        if not (cfg.is_file() and wts.is_file()):
            errors.append(
                f"adapter '{name}' is referenced but not trained: missing "
                f"adapter_config.json/adapter_model.safetensors in {adir}. "
                f"Train it, or remove the `adapter: {name}` line to ship the base model."
            )
    return errors


def _iter_config_paths(doc) -> list[str]:
    out: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "config_path" and isinstance(v, str):
                    out.append(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for i in x:
                walk(i)

    walk(doc)
    return out


def _frontmatter_name(skill_md: Path) -> str | None:
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    try:
        fm = yaml.safe_load(text[3:end]) or {}
    except yaml.YAMLError:
        return None
    return fm.get("name")


_ADAPTER_LINE = re.compile(r"^\s*adapter:\s*\S+\s*$", re.MULTILINE)


def package(sub: Path, out: Path, ship_base: bool = False) -> None:
    """Zip the submission. If ship_base, strip `adapter:` lines from *.yaml and omit
    the adapters/ directory, producing a valid base-model-only submission."""
    skip = {".DS_Store"}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(sub.rglob("*")):
            if not p.is_file() or p.name in skip or ".git" in p.parts:
                continue
            rel = p.relative_to(sub)
            if ship_base and rel.parts and rel.parts[0] == "adapters":
                continue
            if ship_base and p.suffix in (".yaml", ".yml"):
                z.writestr(str(rel), _ADAPTER_LINE.sub("", p.read_text(encoding="utf-8")))
            else:
                z.write(p, rel)
    tag = " (base model, adapters stripped)" if ship_base else ""
    print(f"wrote {out}  ({out.stat().st_size/1024:.1f} KiB){tag}")


def main() -> int:
    ap = argparse.ArgumentParser()
    repo = Path(__file__).resolve().parent.parent
    ap.add_argument("--sub", default=str(repo / "submission"), help="submission directory")
    ap.add_argument("--out", default=str(repo / "submission.zip"), help="output zip path")
    ap.add_argument("--check-only", action="store_true", help="validate only; do not zip")
    ap.add_argument("--ship-base", action="store_true",
                    help="strip `adapter:` lines and omit adapters/ -> valid base-model zip")
    args = ap.parse_args()

    sub = Path(args.sub)
    errors = validate(sub)
    if args.ship_base:
        # In base mode, dangling-adapter errors are expected and handled by stripping.
        errors = [e for e in errors if "is referenced but not trained" not in e]
    if errors:
        print("VALIDATION FAILED:\n", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("validation OK: agent.yaml present, one allowed model, includes/skills resolve.")
    if args.check_only:
        return 0
    package(sub, Path(args.out), ship_base=args.ship_base)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
