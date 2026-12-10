"""backend/airflow.py: time parsing and errors raised as PipelineError."""

from datetime import datetime, timezone
from unittest.mock import Mock

import pytest
import requests

from backend import airflow
from backend.errors import PipelineError


@pytest.mark.parametrize("text", [
    "2026-01-02T03:04:05+00:00",
    "2026-01-02T03:04:05Z",
    "2026-01-02T05:04:05+02:00",
])
def test_parse_time_returns_utc(text):
    assert airflow.parse_time(text) == datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def test_parse_time_of_nothing():
    assert airflow.parse_time(None) is None
    assert airflow.parse_time("") is None


def response(status, body=None):
    result = Mock(status_code=status, ok=status < 400)
    result.json.return_value = body
    result.raise_for_status.side_effect = (
        requests.HTTPError(f"HTTP {status}") if status >= 400 else None
    )
    return result


@pytest.fixture
def http(monkeypatch):
    fake = Mock()
    monkeypatch.setattr(airflow.requests, "request", fake)
    return fake


def test_missing_run_is_none(http):
    http.return_value = response(404)
    assert airflow.get_run("dag", "run") is None


@pytest.mark.parametrize("call", [
    lambda: airflow.get_run("dag", "run"),
    lambda: airflow.get_recent_runs("dag"),
    lambda: airflow.get_failed_tasks("dag", "run"),
])
def test_read_errors_become_pipeline_errors(http, call):
    http.side_effect = requests.ConnectionError("down")
    with pytest.raises(PipelineError):
        call()

    http.side_effect = None
    http.return_value = response(500)
    with pytest.raises(PipelineError):
        call()


def test_recent_runs(http):
    http.return_value = response(200, {"dag_runs": [{"dag_run_id": "a"}]})
    assert airflow.get_recent_runs("dag") == [{"dag_run_id": "a"}]
