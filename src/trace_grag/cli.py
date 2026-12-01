"""Command-line interface for the installed TRACE-GRAG package.

Exposes the library's core, dependency-light capabilities (graph building, symbol
search, lexical retrieval) so `trace-grag ...` works after `pip install`. The heavier
experiment drivers (benchmark build, localization runs, evaluation) remain as dev-only
scripts under ``scripts/`` in the source tree.

    trace-grag version
    trace-grag graph  PATH [--repo NAME]            # parse a repo, print graph stats
    trace-grag search PATH "QUERY" [--k 10]          # BM25 ranking of symbols for a query
"""
from __future__ import annotations

import argparse
import sys

from trace_grag import PythonParser, RepoGraph, __version__


def _build_graph(path: str, repo: str) -> RepoGraph:
    nodes, edges = PythonParser(path, repo_name=repo).parse()
    g = RepoGraph(repo)
    g.add_nodes(nodes)
    g.add_edges(edges)
    return g


def _cmd_graph(args: argparse.Namespace) -> int:
    g = _build_graph(args.path, args.repo)
    stats = g.stats()
    print(f"repo: {args.repo}")
    print(f"nodes by type: {stats.get('nodes_by_type')}")
    print(f"edges by type: {stats.get('edges_by_type')}")
    if "unresolved_targets" in stats:
        print(f"unresolved targets (recorded, not invented): {stats['unresolved_targets']}")
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    from trace_grag.retrieval.lexical import BM25Retriever

    g = _build_graph(args.path, args.repo)
    ranked = BM25Retriever().rank(args.query, g)[: args.k]
    if not ranked:
        print("(no candidates)")
        return 0
    nodes = g._nodes
    for i, (nid, score) in enumerate(ranked, 1):
        name = nodes[nid].qualified_name if nid in nodes else nid
        print(f"{i:>2}. {name:<50} {score:.3f}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="trace-grag", description="TRACE-GRAG CLI")
    ap.add_argument("--version", action="version", version=f"trace-grag {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    p_ver = sub.add_parser("version", help="print the version")
    p_ver.set_defaults(func=lambda a: (print(__version__), 0)[1])

    p_graph = sub.add_parser("graph", help="build a code graph and print stats")
    p_graph.add_argument("path")
    p_graph.add_argument("--repo", default="repo", help="repo name label")
    p_graph.set_defaults(func=_cmd_graph)

    p_search = sub.add_parser("search", help="BM25 symbol search over a repo")
    p_search.add_argument("path")
    p_search.add_argument("query")
    p_search.add_argument("--repo", default="repo")
    p_search.add_argument("--k", type=int, default=10)
    p_search.set_defaults(func=_cmd_search)

    args = ap.parse_args(argv)
    if not getattr(args, "cmd", None):
        ap.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
