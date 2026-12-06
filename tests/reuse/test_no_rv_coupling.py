"""Ensure core agent packages do not import RV host / capabilities."""

from __future__ import annotations

import ast
from pathlib import Path

FORBIDDEN = ("rv_host", "capabilities", "apps.rv_host")
PACKAGES = ("rv_agent_web", "rv_agent_search", "rv_agent_planner", "rv_runtime", "rv_llm")


def _imports_in(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


def test_no_rv_host_imports():
    root = Path(__file__).resolve().parents[2] / "packages"
    offenders: list[str] = []
    for pkg in PACKAGES:
        pkg_dir = root / pkg
        for py in pkg_dir.rglob("*.py"):
            for name in _imports_in(py):
                if any(name == f or name.startswith(f + ".") for f in FORBIDDEN):
                    offenders.append(f"{py}: {name}")
    assert offenders == []


def test_import_agents_standalone():
    import rv_agent_planner
    import rv_agent_search
    import rv_agent_web

    assert rv_agent_web.WebAgent is not None
    assert rv_agent_search.SearchAgent is not None
    assert rv_agent_planner.PlannerAgent is not None
