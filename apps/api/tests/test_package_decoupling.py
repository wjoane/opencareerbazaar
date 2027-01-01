"""Architectural guards for package boundaries.

`ingestion`, `normalization`, and `deduplication` may share code only through
`shared` (normalization additionally through `ai` / `llm_gateway`). Since M21,
`enhancement` sits strictly downstream: it may import `normalization` (plus
`ai` / `llm_gateway` / `shared`) but nothing may import it, and it must not
touch `ingestion` or `deduplication`. Because all packages are co-installed
in one environment, a stray sibling import would still run — these AST scans
are what actually enforce the decoupling.

The app-layer guard additionally keeps `apps/api` on package public APIs:
symbols must be imported from the package top level, not from internal
submodules. `opencareerbazaar_shared` submodules and `opencareerbazaar_ai.prompts`
are themselves public surfaces and stay importable directly.
"""

from __future__ import annotations

import ast
import importlib
import pathlib

import pytest

PIPELINE_PACKAGES = {
    "opencareerbazaar_ingestion",
    "opencareerbazaar_normalization",
    "opencareerbazaar_deduplication",
}

ENHANCEMENT_PACKAGE = "opencareerbazaar_enhancement"

DOCUMENTS_PACKAGE = "opencareerbazaar_documents"

MATCHING_PACKAGE = "opencareerbazaar_matching"

LLM_PACKAGES = {"opencareerbazaar_ai", "opencareerbazaar_llm_gateway"}

LLM_CONSUMER_PACKAGES = {"opencareerbazaar_normalization", ENHANCEMENT_PACKAGE}

PUBLIC_API_ONLY_PACKAGES = PIPELINE_PACKAGES | {
    "opencareerbazaar_llm_gateway",
    ENHANCEMENT_PACKAGE,
    DOCUMENTS_PACKAGE,
}

PUBLIC_SUBMODULE_PREFIXES = ("opencareerbazaar_shared.", "opencareerbazaar_ai.prompts")

APP_ROOT = pathlib.Path(__file__).resolve().parent.parent / "app"
TESTS_ROOT = pathlib.Path(__file__).resolve().parent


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


def _imported_modules(py_file: pathlib.Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module)
    return modules


@pytest.mark.parametrize("package", sorted(PIPELINE_PACKAGES))
def test_no_sibling_pipeline_imports(package: str) -> None:
    root = _package_root(package)
    forbidden = (PIPELINE_PACKAGES - {package}) | {ENHANCEMENT_PACKAGE, DOCUMENTS_PACKAGE}
    offenders: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        bad = _imported_top_levels(py_file) & forbidden
        if bad:
            offenders.append(f"{py_file.relative_to(root)} -> {sorted(bad)}")
    assert not offenders, f"{package} imports sibling pipeline packages:\n" + "\n".join(offenders)


def test_enhancement_imports_only_normalization_of_the_pipeline() -> None:
    root = _package_root(ENHANCEMENT_PACKAGE)
    forbidden = (PIPELINE_PACKAGES - {"opencareerbazaar_normalization"}) | {DOCUMENTS_PACKAGE}
    offenders: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        bad = _imported_top_levels(py_file) & forbidden
        if bad:
            offenders.append(f"{py_file.relative_to(root)} -> {sorted(bad)}")
    assert not offenders, "enhancement may only depend on normalization:\n" + "\n".join(offenders)


def test_documents_stays_out_of_the_job_pipeline() -> None:
    root = _package_root(DOCUMENTS_PACKAGE)
    forbidden = PIPELINE_PACKAGES | {ENHANCEMENT_PACKAGE}
    offenders: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        bad = _imported_top_levels(py_file) & forbidden
        if bad:
            offenders.append(f"{py_file.relative_to(root)} -> {sorted(bad)}")
    assert not offenders, "documents may depend only on shared/ai/llm_gateway:\n" + "\n".join(
        offenders
    )


def test_matching_stays_orm_and_app_free() -> None:
    root = _package_root(MATCHING_PACKAGE)
    forbidden = PIPELINE_PACKAGES | {ENHANCEMENT_PACKAGE, "sqlalchemy", "app"}
    offenders: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        bad = _imported_top_levels(py_file) & forbidden
        if bad:
            offenders.append(f"{py_file.relative_to(root)} -> {sorted(bad)}")
    assert not offenders, (
        "matching must stay ORM-free and app-free (clients are injected):\n" + "\n".join(offenders)
    )


@pytest.mark.parametrize("package", sorted(PIPELINE_PACKAGES - LLM_CONSUMER_PACKAGES))
def test_only_llm_consumers_use_llm_packages(package: str) -> None:
    root = _package_root(package)
    offenders: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        bad = _imported_top_levels(py_file) & LLM_PACKAGES
        if bad:
            offenders.append(f"{py_file.relative_to(root)} -> {sorted(bad)}")
    assert not offenders, (
        f"{package} imports LLM packages reserved to normalization/enhancement:\n"
        + "\n".join(offenders)
    )


def test_shared_remains_a_leaf_package() -> None:
    root = _package_root("opencareerbazaar_shared")
    forbidden = PIPELINE_PACKAGES | LLM_PACKAGES | {ENHANCEMENT_PACKAGE, DOCUMENTS_PACKAGE}
    offenders: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        bad = _imported_top_levels(py_file) & forbidden
        if bad:
            offenders.append(f"{py_file.relative_to(root)} -> {sorted(bad)}")
    assert not offenders, "shared must not depend on pipeline or LLM packages:\n" + "\n".join(
        offenders
    )


@pytest.mark.parametrize("scan_root", [APP_ROOT, TESTS_ROOT], ids=["app", "tests"])
def test_app_uses_package_public_apis_only(scan_root: pathlib.Path) -> None:
    offenders: list[str] = []
    for py_file in sorted(scan_root.rglob("*.py")):
        if py_file == pathlib.Path(__file__).resolve():
            continue
        for module in sorted(_imported_modules(py_file)):
            top_level, _, remainder = module.partition(".")
            if not remainder or top_level not in PUBLIC_API_ONLY_PACKAGES:
                continue
            if module.startswith(PUBLIC_SUBMODULE_PREFIXES):
                continue
            offenders.append(f"{py_file.relative_to(scan_root.parent)} -> {module}")
    assert not offenders, (
        "apps/api must import these packages via their top-level public API:\n"
        + "\n".join(offenders)
    )
