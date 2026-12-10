"""Rules that turn Airflow runs and output files into a report status."""

import os
from datetime import datetime, timedelta, timezone

import pytest

from backend import config, failure_messages, solar_status_sync
from tests.fakes import FakeSolarQueries

TRIGGERED = datetime(2026, 1, 2, 3, 0, tzinfo=timezone.utc)
NAME = "site_a"


class FakeAirflow:
    def __init__(self):
        self.first = None
        self.second = []
        self.failed_tasks = []
        self.asked_for_tasks = []

    def get_run(self, dag_id, run_id):
        if isinstance(self.first, Exception):
            raise self.first
        return self.first

    def get_recent_runs(self, dag_id):
        return self.second

    def get_failed_tasks(self, dag_id, run_id):
        self.asked_for_tasks.append((dag_id, run_id))
        return self.failed_tasks


@pytest.fixture
def airflow(tmp_path, monkeypatch):
    fake = FakeAirflow()
    monkeypatch.setattr(solar_status_sync, "airflow", fake)
    monkeypatch.setattr(failure_messages, "airflow", fake)
    monkeypatch.setattr(config, "FAILURE_MESSAGES", {
        config.SOLAR_PREPROCESSING_DAG_ID: {"read_images": "Check the images."},
        "Second": {"make_map": "Mapping failed."},
    })
    monkeypatch.setattr(config, "SOLAR_DIR", tmp_path)
    monkeypatch.setattr(config, "SOLAR_PROCESSING_DAG_ID", "Second")
    return fake


def run(state, end=None, start=TRIGGERED, name=NAME):
    return {
        "state": state,
        "start_date": start and start.isoformat(),
        "end_date": end and end.isoformat(),
        "conf": {"report_name": name},
    }


def write_html(when, content="<html>"):
    outputs = config.SOLAR_DIR / NAME / config.SOLAR_OUTPUTS
    outputs.mkdir(parents=True, exist_ok=True)
    path = outputs / "Report.html"
    path.write_text(content)
    os.utime(path, (when.timestamp(), when.timestamp()))
    return str(path)


def evaluate(after):
    report = {
        "report_name": NAME,
        "pipeline_run_id": "run-1",
        "triggered_at": TRIGGERED.replace(tzinfo=None),
    }
    return solar_status_sync.evaluate(report, TRIGGERED + after)


MINUTE = timedelta(minutes=1)
DONE = TRIGGERED + 10 * MINUTE


@pytest.mark.parametrize("first, after, status", [
    (None, 0.5 * MINUTE, "Queued"),
    (None, 2 * MINUTE, "Failed"),
    (run("queued", start=None), 2 * MINUTE, "Queued"),
    (run("running"), 2 * MINUTE, "Processing"),
    (run("failed"), 2 * MINUTE, "Failed"),
])
def test_first_run(airflow, first, after, status):
    airflow.first = first
    assert evaluate(after)[0] == status


@pytest.mark.parametrize("state, status", [
    ("queued", "Processing"),
    ("running", "Processing"),
    ("failed", "Failed"),
])
def test_second_run_decides_after_the_first(airflow, state, status):
    airflow.first = run("success", DONE)
    airflow.second = [run(state)]
    write_html(DONE)

    assert evaluate(60 * MINUTE)[0] == status


def test_completed_needs_the_html_report(airflow):
    airflow.first = run("success", DONE)
    airflow.second = [run("success", DONE)]

    assert evaluate(11 * MINUTE)[0] == "Processing"
    assert evaluate(16 * MINUTE)[0] == "Failed"

    path = write_html(DONE)
    assert evaluate(11 * MINUTE) == ("Completed", None, path)


@pytest.mark.parametrize("dag_id, runs", [
    (None, []),
    ("Second", []),
    ("Second", [run("failed", name="other")]),
    ("Second", [run("failed", start=TRIGGERED - MINUTE)]),
    ("Second", [{"state": "failed", "start_date": None, "conf": None}]),
])
def test_without_a_matching_second_run(airflow, monkeypatch, dag_id, runs):
    monkeypatch.setattr(config, "SOLAR_PROCESSING_DAG_ID", dag_id)
    airflow.first = run("success", DONE)
    airflow.second = runs

    assert evaluate(60 * MINUTE)[0] == "Processing"
    assert evaluate(timedelta(hours=25))[0] == "Failed"

    path = write_html(TRIGGERED + 60 * MINUTE)
    assert evaluate(60.5 * MINUTE)[0] == "Processing"
    assert evaluate(61 * MINUTE) == ("Completed", None, path)


def test_old_or_empty_html_is_ignored(airflow):
    airflow.first = run("success", DONE)

    write_html(TRIGGERED - MINUTE)
    assert evaluate(60 * MINUTE)[0] == "Processing"

    write_html(DONE, content="")
    assert evaluate(60 * MINUTE)[0] == "Processing"


@pytest.fixture
def db(monkeypatch):
    db = FakeSolarQueries()
    monkeypatch.setattr(solar_status_sync, "queries", db)
    db.create_report(report_name=NAME)
    db.claim_for_processing(1, "run-1", TRIGGERED.replace(tzinfo=None))
    return db


def test_sync_updates_the_database(airflow, db):
    airflow.first = run("failed")
    airflow.failed_tasks = [{"task_id": "read_images"}]
    solar_status_sync.sync_once()

    assert db.rows[1]["status"] == "Failed"
    assert db.rows[1]["error_message"] == "Check the images."
    assert airflow.asked_for_tasks == [("SolarPreprocessingPipeline", "run-1")]


def test_second_run_failure_explains_the_second_run(airflow):
    airflow.first = run("success", DONE)
    airflow.second = [{**run("failed"), "dag_run_id": "second-1"}]
    airflow.failed_tasks = [{"task_id": "make_map"}]

    assert evaluate(60 * MINUTE) == ("Failed", "Mapping failed.", None)
    assert airflow.asked_for_tasks == [("Second", "second-1")]


def test_failure_without_a_known_task(airflow):
    airflow.first = run("failed")
    assert evaluate(60 * MINUTE)[1] == failure_messages.UNKNOWN_CAUSE


def test_unreachable_airflow_changes_nothing(airflow, db):
    airflow.first = ConnectionError("down")
    solar_status_sync.sync_once()

    assert db.rows[1]["status"] == "Queued"
