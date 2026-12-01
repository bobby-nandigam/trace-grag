#!/usr/bin/env python3
"""Local evaluation harness for the TRACE-GRAG agent — Ollama + local Gemma 4.

This is a faithful LOCAL stand-in for the competition harness. It:
  * serves Gemma 4 E2B via Ollama (native tool-calling over /api/chat);
  * implements the competition's predefined tools (run_command, read_file,
    edit_file, write_file, get_code_neighbors, search_similar_code,
    get_code_subgraph, get_status, submit_patch) over a real git workspace;
  * backs the three code-graph tools with the project's own `trace_grag` package
    (RepoGraph + nomic-embed-text embeddings) — so the Paper-Track pipeline is the
    harness's graph engine;
  * loads the ACTUAL submission system prompt (submission/prompts/system.md);
  * runs the full localize -> patch -> verify -> submit loop on a buggy repo and
    scores PASS/FAIL by running the task's fail_to_pass / pass_to_pass tests.

What this proves: the prompt + tool strategy actually drives a local Gemma 4 E2B to
localize and fix a bug end-to-end. What it does NOT prove: the exact ADK YAML schema
against the real (proprietary) competition harness — validate that separately.

Usage:
    python harness/local_harness.py                       # default minirepo div-by-zero task
    python harness/local_harness.py --model gemma4:e2b --max-steps 25 --task-budget 900
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from trace_grag import PythonParser, RepoGraph  # noqa: E402

OLLAMA = "http://localhost:11434"
SYSTEM_MD = REPO / "submission" / "prompts" / "system.md"


# ───────────────────────── Ollama client ──────────────────────────
def _post(path: str, payload: dict, timeout: int = 300) -> dict:
    req = urllib.request.Request(
        f"{OLLAMA}{path}", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def embed(text: str, model: str = "nomic-embed-text") -> list[float]:
    return _post("/api/embeddings", {"model": model, "prompt": text[:4000]})["embedding"]


def _cos(a: list[float], b: list[float]) -> float:
    s = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return s / (na * nb)


# ───────────────────────── Task definition ──────────────────────────
class Task:
    """A SWE-bench-style task: a repo workspace at a base state with a failing test."""

    def __init__(self, name: str, repo_src: Path, issue: str,
                 test_cmd: str, fail_to_pass: list[str], pass_to_pass: list[str],
                 setup):
        self.name = name
        self.repo_src = repo_src
        self.issue = issue
        self.test_cmd = test_cmd
        self.fail_to_pass = fail_to_pass
        self.pass_to_pass = pass_to_pass
        self.setup = setup  # callable(workspace_path) applied before the base commit


def minirepo_divzero_task() -> Task:
    """calc.divide has no zero-division guard; add a ValueError guard."""
    def setup(ws: Path):
        # Add the (failing) regression test the harness will score against.
        tf = ws / "tests" / "test_core.py"
        tf.write_text(tf.read_text() + (
            "\n\ndef test_divide_by_zero():\n"
            "    import pytest\n"
            "    with pytest.raises(ValueError):\n"
            "        divide(1, 0)\n"
        ))
    issue = (
        "`calc.core.divide` crashes with an unhandled `ZeroDivisionError` when the "
        "divisor is 0.\n\n"
        "Reproduction:\n"
        "    >>> from calc.core import divide\n"
        "    >>> divide(1, 0)\n"
        "    ZeroDivisionError: division by zero\n\n"
        "Expected: dividing by zero should raise a `ValueError` with a clear message "
        "(e.g. 'cannot divide by zero') instead of leaking ZeroDivisionError, so callers "
        "can handle it uniformly. Please fix the implementation. Do not change the tests."
    )
    return Task(
        name="minirepo__divide-by-zero",
        repo_src=REPO / "data" / "sample" / "minirepo",
        issue=issue,
        test_cmd="python -m pytest -q",
        fail_to_pass=["tests/test_core.py::test_divide_by_zero"],
        pass_to_pass=["tests/test_core.py::test_add",
                      "tests/test_core.py::test_divide",
                      "tests/test_core.py::test_calculator_run"],
        setup=setup,
    )


# ───────────────────────── Workspace + tools ──────────────────────────
class Workspace:
    def __init__(self, task: Task, root: Path):
        self.task = task
        self.root = root
        self.graph: RepoGraph | None = None
        self._emb: dict[str, list[float]] = {}
        self.budget_s = 0.0
        self.submitted_diff: str | None = None

    # -- lifecycle --
    def prepare(self):
        shutil.copytree(self.task.repo_src, self.root, dirs_exist_ok=True)
        self.task.setup(self.root)
        # Keep bytecode out of the captured patch (submit_patch stages untracked files).
        (self.root / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n")
        self._git("init", "-q")
        self._git("config", "user.email", "harness@local")
        self._git("config", "user.name", "harness")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "base commit (with failing regression test)")
        self._build_graph()

    def _git(self, *args) -> str:
        return subprocess.run(["git", "-C", str(self.root), *args],
                              capture_output=True, text=True).stdout

    def _build_graph(self):
        nodes, edges = PythonParser(str(self.root), repo_name=self.task.name).parse()
        g = RepoGraph(self.task.name)
        g.add_nodes(nodes)
        g.add_edges(edges)
        self.graph = g

    # -- helpers --
    def _safe(self, filepath: str) -> Path:
        p = (self.root / filepath).resolve()
        if not str(p).startswith(str(self.root.resolve())):
            raise ValueError("path escapes workspace")
        return p

    def _fmt_node(self, nid: str) -> str:
        n = self.graph.node(nid)
        if not n:
            return nid
        return f"{n.qualified_name or n.name} [{n.type.value}] {n.file_path}:{n.start_line}-{n.end_line}"

    def _resolve(self, symbol: str) -> list[str]:
        g = self.graph
        hits = g.find_by_name(symbol) or g.search_symbols(symbol, limit=5)
        return [h.id for h in hits]

    # ───── the competition tools ─────
    def run_command(self, command: str) -> str:
        try:
            r = subprocess.run(["/bin/bash", "-c", command], cwd=self.root,
                               capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return "ERROR: command timed out after 120s"
        out = (r.stdout or "") + (r.stderr or "")
        return out[-6000:] if len(out) > 6000 else out or "(no output)"

    def read_file(self, filepath: str, start_line=None, end_line=None) -> str:
        p = self._safe(filepath)
        if not p.is_file():
            return f"ERROR: no such file: {filepath}"
        lines = p.read_text(errors="replace").splitlines()
        s = (start_line or 1) - 1
        e = end_line or len(lines)
        chunk = lines[max(0, s):e]
        return "\n".join(f"{i}: {ln}" for i, ln in enumerate(chunk, start=max(1, s + 1)))

    def edit_file(self, filepath: str, old_string: str, new_string: str,
                  allow_multiple: bool = False) -> str:
        p = self._safe(filepath)
        if not p.is_file():
            return f"ERROR: no such file: {filepath}"
        text = p.read_text()
        cnt = text.count(old_string)
        if cnt == 0:
            return "ERROR: old_string not found"
        if cnt > 1 and not allow_multiple:
            return f"ERROR: old_string occurs {cnt}x; pass allow_multiple=true or disambiguate"
        p.write_text(text.replace(old_string, new_string))
        self._build_graph()  # keep the graph fresh after edits
        return f"OK: replaced {cnt if allow_multiple else 1} occurrence(s) in {filepath}"

    def write_file(self, filepath: str, content: str) -> str:
        p = self._safe(filepath)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        self._build_graph()
        return f"OK: wrote {filepath} ({len(content)} bytes)"

    def get_code_neighbors(self, node: str, edge_type: str | None = None,
                           max_neighbors: int = 50) -> str:
        ids = self._resolve(node)
        if not ids:
            return f"(no symbol matching '{node}')"
        out = []
        for nid in ids[:2]:
            nb = sorted(self.graph.neighbors(nid, depth=1))[:max_neighbors]
            out.append(f"neighbors of {self._fmt_node(nid)}:")
            out += [f"  - {self._fmt_node(x)}" for x in nb] or ["  (none)"]
        return "\n".join(out)

    def search_similar_code(self, query: str, k: int = 10) -> str:
        g = self.graph
        cands = [n for n in g._nodes.values() if n.type.value in ("FUNCTION", "METHOD", "CLASS")]
        qv = embed(query)
        scored = []
        for n in cands:
            if n.id not in self._emb:
                doc = " ".join(x for x in [n.qualified_name, n.signature, n.docstring] if x)
                self._emb[n.id] = embed(doc or n.name)
            scored.append((_cos(qv, self._emb[n.id]), n.id))
        scored.sort(reverse=True)
        return "\n".join(f"{s:.3f}  {self._fmt_node(nid)}" for s, nid in scored[:k]) or "(none)"

    def get_code_subgraph(self, nodes: list[str]) -> str:
        seeds = [i for sym in nodes for i in self._resolve(sym)[:1]]
        if not seeds:
            return "(no matching symbols)"
        sub = self.graph.connected_subgraph(seeds, depth=1)
        lines = ["nodes:"] + [f"  - {self._fmt_node(x)}" for x in sorted(sub)]
        edges = []
        for u in sub:
            for v in sub:
                for e in self.graph.edges_between(u, v):
                    edges.append(f"  - {self._fmt_node(u).split(' ')[0]} --{e.type.value}--> "
                                 f"{self._fmt_node(v).split(' ')[0]}")
        lines += ["edges:"] + (edges or ["  (none)"])
        return "\n".join(lines)

    def get_status(self) -> str:
        self._git("add", "-N", ".")
        diff = self._git("diff", "HEAD")
        return (f"budget_used_s={self.budget_s:.0f}  patch_staged={'yes' if diff.strip() else 'no'}  "
                f"diff_lines={len(diff.splitlines())}")

    def submit_patch(self) -> str:
        self._git("add", "-N", ".")
        self.submitted_diff = self._git("diff", "HEAD")
        n = len(self.submitted_diff.splitlines())
        return f"OK: captured git diff HEAD ({n} lines). Submission recorded."


# ───────────────────────── Tool schemas for Ollama ──────────────────────────
TOOLS = [
    {"type": "function", "function": {"name": "run_command", "description":
        "Run a bash command in the repo workspace (/workspace). Use for grep and running tests.",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}},
                       "required": ["command"]}}},
    {"type": "function", "function": {"name": "read_file", "description":
        "Read a file, optionally a 1-indexed inclusive line range.",
        "parameters": {"type": "object", "properties": {
            "filepath": {"type": "string"}, "start_line": {"type": "integer"},
            "end_line": {"type": "integer"}}, "required": ["filepath"]}}},
    {"type": "function", "function": {"name": "edit_file", "description":
        "Replace old_string with new_string in an existing file. Do not edit tests.",
        "parameters": {"type": "object", "properties": {
            "filepath": {"type": "string"}, "old_string": {"type": "string"},
            "new_string": {"type": "string"}, "allow_multiple": {"type": "boolean"}},
            "required": ["filepath", "old_string", "new_string"]}}},
    {"type": "function", "function": {"name": "write_file", "description":
        "Create or overwrite a file.", "parameters": {"type": "object", "properties": {
            "filepath": {"type": "string"}, "content": {"type": "string"}},
            "required": ["filepath", "content"]}}},
    {"type": "function", "function": {"name": "get_code_neighbors", "description":
        "Callers/callees/dependencies of a symbol in the code graph.",
        "parameters": {"type": "object", "properties": {
            "node": {"type": "string"}, "edge_type": {"type": "string"},
            "max_neighbors": {"type": "integer"}}, "required": ["node"]}}},
    {"type": "function", "function": {"name": "search_similar_code", "description":
        "Top-k graph symbols by semantic similarity to the query.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"}, "k": {"type": "integer"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "get_code_subgraph", "description":
        "Induced subgraph (nodes + edges) over a list of symbols.",
        "parameters": {"type": "object", "properties": {
            "nodes": {"type": "array", "items": {"type": "string"}}}, "required": ["nodes"]}}},
    {"type": "function", "function": {"name": "get_status", "description":
        "Live budget consumption and patch status.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "submit_patch", "description":
        "Stage changes and capture git diff HEAD as the final patch. Call when done.",
        "parameters": {"type": "object", "properties": {}}}},
]


# Positional-arg order per tool, so we can parse Gemma's Python-style tool calls.
_TOOL_PARAMS = {
    "run_command": ["command"],
    "read_file": ["filepath", "start_line", "end_line"],
    "edit_file": ["filepath", "old_string", "new_string", "allow_multiple"],
    "write_file": ["filepath", "content"],
    "get_code_neighbors": ["node", "edge_type", "max_neighbors"],
    "search_similar_code": ["query", "k"],
    "get_code_subgraph": ["nodes"],
    "get_status": [],
    "submit_patch": [],
}
_TOOLCODE = re.compile(r"```(?:tool_code|python|tool_call)?\s*(.*?)```", re.DOTALL)


def parse_toolcode(content: str) -> list[tuple[str, dict]]:
    """Parse Gemma's ```tool_code ...``` blocks (or bare `name(...)` calls) into
    (tool_name, kwargs). Uses ast so positional and keyword args, and literals, are
    handled; non-literal args are stringified."""
    import ast

    blocks = _TOOLCODE.findall(content)
    if not blocks:
        # Bare call on its own, e.g. a line `run_command(command="...")`
        blocks = [content] if any(f"{t}(" in content for t in _TOOL_PARAMS) else []
    out: list[tuple[str, dict]] = []
    for block in blocks:
        try:
            tree = ast.parse(block.strip())
        except SyntaxError:
            continue
        for stmt in tree.body:
            expr = stmt.value if isinstance(stmt, ast.Expr) else None
            # Bare no-arg tool name on its own line, e.g. `submit_patch` without ().
            if isinstance(expr, ast.Name) and expr.id in ("submit_patch", "get_status"):
                out.append((expr.id, {}))
                continue
            # Find the innermost call (unwrap print(...) wrappers).
            node = expr
            while isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id == "print" and node.args:
                node = node.args[0]
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            # unwrap default_api.run_command / print(...) etc. -> attribute or name
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
            if name not in _TOOL_PARAMS:
                continue
            params = _TOOL_PARAMS[name]
            args: dict = {}
            for i, a in enumerate(node.args):
                if i < len(params):
                    args[params[i]] = _literal(a)
            for kw in node.keywords:
                if kw.arg:
                    args[kw.arg] = _literal(kw.value)
            out.append((name, args))
    return out


def _literal(node):
    import ast
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return ast.unparse(node) if hasattr(ast, "unparse") else None


# Tolerate common argument-name slips from small models (the canonical names match the
# competition harness; this just keeps a minor naming slip from dead-looping the agent).
_ARG_ALIASES = {
    "read_file": {"file": "filepath", "path": "filepath", "filename": "filepath"},
    "edit_file": {"file": "filepath", "path": "filepath", "old": "old_string",
                  "old_str": "old_string", "old_code": "old_string", "new": "new_string",
                  "new_str": "new_string", "new_code": "new_string"},
    "write_file": {"file": "filepath", "path": "filepath", "text": "content", "data": "content"},
    "get_code_neighbors": {"symbol": "node", "name": "node"},
    "search_similar_code": {"q": "query", "text": "query"},
    "get_code_subgraph": {"symbols": "nodes", "node": "nodes"},
}


def dispatch(ws: Workspace, name: str, args: dict) -> str:
    fn = getattr(ws, name, None)
    if fn is None:
        return f"ERROR: unknown tool {name}"
    aliases = _ARG_ALIASES.get(name, {})
    args = {aliases.get(k, k): v for k, v in args.items()}
    if name == "get_code_subgraph" and isinstance(args.get("nodes"), str):
        args["nodes"] = [args["nodes"]]
    try:
        return fn(**args)
    except TypeError as e:
        return f"ERROR: bad arguments for {name}: {e}"
    except Exception as e:  # noqa: BLE001 — surface tool errors to the model
        return f"ERROR in {name}: {e}"


# ───────────────────────── Agent loop ──────────────────────────
def run_agent(ws: Workspace, model: str, max_steps: int, task_budget: float) -> dict:
    system = SYSTEM_MD.read_text()
    user = (f"Repository `{ws.task.name}` is checked out at /workspace (its base commit). "
            f"Test command: `{ws.task.test_cmd}`.\n\n"
            f"ISSUE:\n{ws.task.issue}\n\n"
            f"Investigate and fix by CALLING TOOLS only — no prose. Start now by calling "
            f"run_command to run the failing test `{ws.task.fail_to_pass[0]}`. Then localize, "
            f"edit the implementation, re-run the test, and call submit_patch when it passes.")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    transcript = []
    last_sig, repeats = None, 0
    t0 = time.time()
    for step in range(1, max_steps + 1):
        ws.budget_s = time.time() - t0
        if ws.budget_s > task_budget:
            transcript.append(("budget", f"task budget {task_budget}s exceeded"))
            break
        resp = _post("/api/chat", {"model": model, "messages": messages, "stream": False,
                                   "think": False, "options": {"temperature": 0, "num_ctx": 8192}})
        msg = resp.get("message", {})
        messages.append(msg)
        content = (msg.get("content") or "").strip()
        if content:
            transcript.append(("assistant", content[:500]))
            print(f"  step {step} [assistant]: {re.sub(chr(92)+'s+', ' ', content)[:200]}")

        # Prefer native structured tool_calls; otherwise parse Gemma's tool_code blocks.
        calls: list[tuple[str, dict]] = []
        for c in (msg.get("tool_calls") or []):
            fargs = c["function"].get("arguments") or {}
            if isinstance(fargs, str):
                try:
                    fargs = json.loads(fargs)
                except json.JSONDecodeError:
                    fargs = {}
            calls.append((c["function"]["name"], fargs))
        if not calls and content:
            calls = parse_toolcode(content)

        if not calls:
            if ws.submitted_diff is None and step < max_steps:
                messages.append({"role": "user", "content":
                    "You did not call any tool. Do not explain or simulate. Emit a single "
                    "```tool_code``` block calling one tool (run_command, read_file, edit_file, "
                    "or submit_patch)."})
                continue
            break

        results = []
        errored = False
        for fname, fargs in calls:
            result = dispatch(ws, fname, fargs)
            short = re.sub(r"\s+", " ", result)[:160]
            transcript.append(("tool", f"{fname}({json.dumps(fargs)[:100]}) -> {short}"))
            print(f"  step {step}: {fname}({json.dumps(fargs)[:90]}) -> {short}")
            results.append(f"{fname} ->\n{result}")
            errored = errored or result.startswith("ERROR")
            if fname == "submit_patch":
                break
        # Feed tool outputs back. Gemma expects results in a ```tool_output``` turn.
        messages.append({"role": "user",
                         "content": "```tool_output\n" + "\n\n".join(results) + "\n```"})

        # Loop-guard: break out of a repeated identical call (common small-model stall).
        sig = json.dumps(sorted((n, sorted(a.items())) for n, a in calls), default=str)
        repeats = repeats + 1 if sig == last_sig else 0
        last_sig = sig
        if errored and repeats >= 1:
            params = ", ".join(_TOOL_PARAMS.get(calls[0][0], [])) or "(none)"
            messages.append({"role": "user", "content":
                f"That call failed again. The tool `{calls[0][0]}` takes exactly these "
                f"parameters: {params}. Use those exact names, or try a different tool."})
        if repeats >= 3:
            transcript.append(("stall", f"aborted after repeated identical call: {sig[:80]}"))
            print("  (aborted: repeated identical failing call)")
            break
        if ws.submitted_diff is not None:
            break
    return {"steps": step, "budget_s": ws.budget_s, "transcript": transcript}


# ───────────────────────── Scoring ──────────────────────────
def score(ws: Workspace) -> dict:
    def run_tests(tests: list[str]) -> tuple[bool, str]:
        r = subprocess.run(["python", "-m", "pytest", "-q", *tests],
                           cwd=ws.root, capture_output=True, text=True, timeout=180)
        return r.returncode == 0, (r.stdout + r.stderr)[-1500:]

    f2p_ok, f2p_out = run_tests(ws.task.fail_to_pass)
    p2p_ok, p2p_out = run_tests(ws.task.pass_to_pass)
    return {"fail_to_pass_now_pass": f2p_ok, "pass_to_pass_still_pass": p2p_ok,
            "PASS": f2p_ok and p2p_ok, "f2p_out": f2p_out, "p2p_out": p2p_out}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemma4:e2b")
    ap.add_argument("--max-steps", type=int, default=25)
    ap.add_argument("--task-budget", type=float, default=900)
    ap.add_argument("--keep", action="store_true", help="keep the workspace dir")
    args = ap.parse_args()

    # preflight
    try:
        urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=5)
    except (urllib.error.URLError, OSError):
        print("ERROR: Ollama not reachable at :11434. Run `ollama serve`.", file=sys.stderr)
        return 2

    task = minirepo_divzero_task()
    tmp = Path(tempfile.mkdtemp(prefix="trace_grag_ws_"))
    ws = Workspace(task, tmp / "workspace")
    ws.prepare()

    print(f"=== Task: {task.name} ===")
    print(f"workspace: {ws.root}")
    print(f"graph: {ws.graph.stats()['nodes_by_type']}")
    print("baseline (should FAIL the regression test):")
    base = subprocess.run(["python", "-m", "pytest", "-q", *task.fail_to_pass],
                          cwd=ws.root, capture_output=True, text=True)
    print("  " + (base.stdout + base.stderr).strip().splitlines()[-1])
    print(f"\n=== Agent run (model={args.model}) ===")

    run = run_agent(ws, args.model, args.max_steps, args.task_budget)
    print(f"\nsteps={run['steps']}  budget_s={run['budget_s']:.0f}  "
          f"submitted={'yes' if ws.submitted_diff is not None else 'no'}")

    print("\n=== Captured patch (git diff HEAD) ===")
    print(ws.submitted_diff.strip() if ws.submitted_diff else "(no patch submitted)")

    print("\n=== Scoring ===")
    sc = score(ws)
    print(f"fail_to_pass now pass:   {sc['fail_to_pass_now_pass']}")
    print(f"pass_to_pass still pass: {sc['pass_to_pass_still_pass']}")
    verdict = "PASS ✅" if sc["PASS"] else "FAIL ❌"
    print(f"\nRESULT: {verdict}")
    if not sc["PASS"]:
        print("--- fail_to_pass output ---\n" + sc["f2p_out"])

    if not args.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print(f"\n(workspace kept at {ws.root})")
    return 0 if sc["PASS"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
