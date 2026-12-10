"""Each layer only imports what it may.

The frontend only uses the HTTP API. The backend uses the database, never the
reverse. Endpoints go through the services, and only the Airflow client uses
the HTTP library. The scripts stand alone.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN = {
    "frontend": {"backend", "database", "mysql"},
    "backend": {"frontend", "streamlit", "mysql"},
    "database": {"frontend", "backend", "streamlit"},
    "scripts": {"frontend", "backend", "database"},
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


def test_endpoints_go_through_services():
    # main.py wires the app together and runs the migrations on startup.
    for path in (ROOT / "backend" / "api").glob("*.py"):
        if path.name == "main.py":
            continue
        assert "database" not in set(imported_packages(path)), (
            f"{path.relative_to(ROOT)} must call a service, not the database"
        )


def test_only_the_airflow_client_uses_requests():
    for path in (ROOT / "backend").rglob("*.py"):
        if path.name == "airflow.py":
            continue
        assert "requests" not in set(imported_packages(path)), (
            f"{path.relative_to(ROOT)} must use backend/airflow.py"
        )
