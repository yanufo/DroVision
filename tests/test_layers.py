"""The frontend only uses the HTTP API. The backend uses the database, never the reverse."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN = {
    "frontend": {"backend", "database", "mysql"},
    "backend": {"frontend", "streamlit", "mysql"},
    "database": {"frontend", "backend", "streamlit"},
}


def imported_packages(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module.split(".")[0]


@pytest.mark.parametrize("layer", FORBIDDEN)
def test_layer_imports(layer):
    files = list((ROOT / layer).rglob("*.py"))
    assert files

    for path in files:
        bad = FORBIDDEN[layer] & set(imported_packages(path))
        assert not bad, f"{path.relative_to(ROOT)} must not import {bad}"
