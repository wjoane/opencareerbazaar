"""Architectural guard: pipeline-stage packages must not import each other.

`ingestion`, `normalization`, and `deduplication` may share code only through
`shared` (normalization additionally through `ai` / `llm_gateway`). Because all
packages are co-installed in one environment, a stray sibling import would still
run — this AST scan is what actually enforces the M14 decoupling.
"""

from __future__ import annotations

import ast
import importlib
import pathlib

import pytest

PIPELINE_PACKAGES = {
    "jobfitengine_ingestion",
    "jobfitengine_normalization",
    "jobfitengine_deduplication",
}


def _package_root(name: str) -> pathlib.Path:
    module = importlib.import_module(name)
    assert module.__file__ is not None
    return pathlib.Path(module.__file__).parent


def _imported_top_levels(py_file: pathlib.Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


@pytest.mark.parametrize("package", sorted(PIPELINE_PACKAGES))
def test_no_sibling_pipeline_imports(package: str) -> None:
    root = _package_root(package)
    siblings = PIPELINE_PACKAGES - {package}
    offenders: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        bad = _imported_top_levels(py_file) & siblings
        if bad:
            offenders.append(f"{py_file.relative_to(root)} -> {sorted(bad)}")
    assert not offenders, f"{package} imports sibling pipeline packages:\n" + "\n".join(offenders)
