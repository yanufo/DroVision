"""Rules that turn EGATWorkflowPipeline runs into a Right-of-Way report status."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from backend import config, failure_messages, row_status_sync

NAME = "7_2026-01-02_030405_15"
CREATED = datetime(2026, 1, 2, 3, 0, tzinfo=timezone.utc)
MINUTE = timedelta(minutes=1)


def run(state, run_id="run-1", when=CREATED + MINUTE, subfolder=f"{NAME}.dropbox"):
    return {
        "dag_run_id": run_id,
        "state": state,
        "logical_date": when.isoformat(),
        "start_date": None,
        "conf": {"MonitoredPath": "/data/EGAT/inspections/row", "InspectionSubfolder": subfolder},
    }


class FakeAirflow:
    def __init__(self):
        self.runs = []
        self.failed_tasks = []

    def get_failed_tasks(self, dag_id, run_id):
        assert (dag_id, run_id) == ("EGATWorkflowPipeline", "run-1")
        return self.failed_tasks

    def get_recent_runs(self, dag_id):
        assert dag_id == "EGATWorkflowPipeline"
        if isinstance(self.runs, Exception):
            raise self.runs
        return self.runs

    def get_run(self, dag_id, run_id):
        if isinstance(self.runs, Exception):
            raise self.runs
        return next((r for r in self.runs if r["dag_run_id"] == run_id), None)


class FakeRowQueries:
    def __init__(self):
        self.rows = {}
        self.files = {}

    def get_unfinished_reports(self):
        return [
            dict(row) for row in self.rows.values()
            if row["status"] in ("Queued", "Processing")
        ]

    def update_status(self, report_id, status, pipeline_run_id, error_message=None):
        self.rows[report_id].update(
            status=status,
            pipeline_run_id=pipeline_run_id,
            error_message=error_message,
        )

    def save_report_files(self, report_id, report_path, video_path, debug_path):
        self.files[report_id] = (report_path, video_path, debug_path)


@pytest.fixture
def airflow(monkeypatch, tmp_path):
    fake = FakeAirflow()
    monkeypatch.setattr(row_status_sync, "airflow", fake)
    monkeypatch.setattr(failure_messages, "airflow", fake)
    monkeypatch.setattr(config, "FAILURE_MESSAGES", {
        "EGATWorkflowPipeline": {"read_srt": "Check the .srt file."},
    })
    monkeypatch.setattr(config, "INPUT_DIR", tmp_path / "in")
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "out")
    monkeypatch.setattr(config, "ROW_START_TIMEOUT_MINUTES", 60)
    return fake


@pytest.fixture
def db(monkeypatch):
    fake = FakeRowQueries()
    fake.rows[1] = {
        "id": 1,
        "filename": NAME,
        "status": "Queued",
        "pipeline_run_id": None,
        "error_message": None,
        "created_at": CREATED.replace(tzinfo=None),  # as MySQL returns it
    }
    monkeypatch.setattr(row_status_sync, "queries", fake)
    return fake


def evaluate(db, after):
    """(status, run ID), without the error message."""
    return row_status_sync.evaluate(dict(db.rows[1]), CREATED + after)[:2]


@pytest.mark.parametrize("state, status", [
    ("queued", "Queued"),
    ("running", "Processing"),
    ("success", "Completed"),
    ("failed", "Failed"),
])
def test_run_state(airflow, db, state, status):
    airflow.runs = [run(state)]
    assert evaluate(db, 2 * MINUTE) == (status, "run-1")


def test_no_run_waits_then_fails(airflow, db):
    assert evaluate(db, 30 * MINUTE) == ("Queued", None)
    assert evaluate(db, 61 * MINUTE) == ("Failed", None)


@pytest.mark.parametrize("other", [
    run("failed", when=CREATED - 10 * MINUTE),  # earlier report with the same name
    run("failed", subfolder="other.dropbox"),
    {**run("failed"), "conf": None},
])
def test_other_runs_are_ignored(airflow, db, other):
    airflow.runs = [other]
    assert evaluate(db, 2 * MINUTE) == ("Queued", None)


def test_subfolder_without_extension_matches(airflow, db):
    airflow.runs = [run("running", subfolder=NAME)]
    assert evaluate(db, 2 * MINUTE) == ("Processing", "run-1")


def test_recorded_run_is_asked_directly(airflow, db):
    db.rows[1]["pipeline_run_id"] = "run-9"
    airflow.runs = [run("running", run_id="run-9", subfolder="renamed")]
    assert evaluate(db, 2 * MINUTE) == ("Processing", "run-9")


def test_recorded_run_missing_in_airflow_fails(airflow, db):
    db.rows[1]["pipeline_run_id"] = "gone"
    assert evaluate(db, 2 * MINUTE) == ("Failed", "gone")


def test_sync_records_run_and_status(airflow, db):
    airflow.runs = [run("running")]
    row_status_sync.sync_once()

    assert db.rows[1]["status"] == "Processing"
    assert db.rows[1]["pipeline_run_id"] == "run-1"
    assert db.files == {}


def test_sync_saves_output_paths_on_completion(airflow, db, tmp_path):
    debug = tmp_path / "upload" / "Debug"
    debug.mkdir(parents=True)
    (debug / "d.mp4").touch()
    config.INPUT_DIR.mkdir()
    (config.INPUT_DIR / f"{NAME}.json").write_text(
        json.dumps({"vp_upload_path": str(tmp_path / "upload" / "v.mp4")})
    )
    airflow.runs = [run("success")]

    row_status_sync.sync_once()

    assert db.rows[1]["status"] == "Completed"
    assert db.files[1] == (
        str(config.OUTPUT_DIR / f"{NAME}.html"),
        str(config.OUTPUT_DIR / f"{NAME}.mp4"),
        str(debug / "d.mp4"),
    )


def test_completion_without_debug_json(airflow, db):
    airflow.runs = [run("success")]
    row_status_sync.sync_once()

    assert db.rows[1]["status"] == "Completed"
    assert db.files[1][2] is None


def test_unreachable_airflow_changes_nothing(airflow, db):
    airflow.runs = ConnectionError("down")
    row_status_sync.sync_once()

    assert db.rows[1]["status"] == "Queued"
    assert db.rows[1]["pipeline_run_id"] is None


def test_missing_run_records_a_reason(airflow, db):
    # sync_once uses the real time, long after CREATED
    row_status_sync.sync_once()

    assert db.rows[1]["status"] == "Failed"
    assert "60 minutes" in db.rows[1]["error_message"]


def test_failed_run_records_the_cause(airflow, db):
    airflow.runs = [run("failed")]
    airflow.failed_tasks = [{"task_id": "read_srt"}]
    row_status_sync.sync_once()

    assert (db.rows[1]["status"], db.rows[1]["error_message"]) == (
        "Failed", "Check the .srt file.",
    )


def test_failed_run_without_a_known_task(airflow, db):
    airflow.runs = [run("failed")]
    row_status_sync.sync_once()

    assert db.rows[1]["error_message"] == failure_messages.UNKNOWN_CAUSE
