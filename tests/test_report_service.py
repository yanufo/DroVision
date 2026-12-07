import io
import zipfile
from datetime import datetime
from unittest.mock import Mock

import pytest

from backend import config, report_service
from backend.errors import DuplicateReportError, ValidationError

NAME = "7_2026-01-02_030405_15"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Temp directories plus fake database and Airflow."""
    fake = Mock()
    fake.queries.has_processing_report.return_value = False
    fake.queries.has_duplicate_report.return_value = False
    fake.queries.create_report.return_value = 1
    monkeypatch.setattr(report_service, "queries", fake.queries)
    monkeypatch.setattr(report_service, "airflow", fake.airflow)
    monkeypatch.setattr(config, "INPUT_DIR", tmp_path / "in")
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "out")
    config.OUTPUT_DIR.mkdir()
    return fake


def create(**overrides):
    return report_service.create_report(**{
        "uav_id": "7",
        "inspection_dt": datetime(2026, 1, 2, 3, 4, 5),
        "safe_clearance": 15,
        "video": io.BytesIO(b"video"),
        "srt": io.BytesIO(b"srt"),
        **overrides,
    })


def names(directory):
    return {path.name for path in directory.iterdir()}


@pytest.mark.parametrize("busy, status", [(False, "Processing"), (True, "Queued")])
def test_create(env, busy, status):
    env.queries.has_processing_report.return_value = busy

    assert create() == 1

    saved = env.queries.create_report.call_args.kwargs
    assert (saved["filename"], saved["status"]) == (NAME, status)
    assert (config.INPUT_DIR / f"{NAME}.mp4").read_bytes() == b"video"
    assert (config.INPUT_DIR / f"{NAME}.srt").read_bytes() == b"srt"
    assert (config.INPUT_DIR / f"{NAME}.dropbox").exists()


@pytest.mark.parametrize("field, value", [
    ("video", None),
    ("srt", None),
    ("uav_id", "  "),
    ("safe_clearance", None),
    ("inspection_dt", None),
])
def test_create_rejects_missing_information(env, field, value):
    with pytest.raises(ValidationError):
        create(**{field: value})

    env.queries.create_report.assert_not_called()


def test_zero_clearance_is_valid(env):
    assert create(safe_clearance=0) == 1


def test_create_rejects_duplicate(env):
    env.queries.has_duplicate_report.return_value = True

    with pytest.raises(DuplicateReportError):
        create()

    env.queries.create_report.assert_not_called()
    assert not config.INPUT_DIR.exists()


def test_delete_removes_only_this_report(env):
    create()
    other = f"{NAME}0"
    (config.INPUT_DIR / f"{other}.mp4").touch()
    for name in (f"{NAME}.mp4", f"{NAME}.debug.mp4", f"{other}.mp4"):
        (config.OUTPUT_DIR / name).touch()
    env.queries.get_all_dag_run_id.return_value = "run-1"
    env.queries.get_all_filename.return_value = NAME

    report_service.delete_report(1)

    env.airflow.stop_airflow_run.assert_called_once_with(
        dag_id="EGATWorkflowPipeline", dag_run_id="run-1"
    )
    env.queries.delete_from_database.assert_called_once_with(1)
    assert names(config.INPUT_DIR) == {f"{other}.mp4"}
    assert names(config.OUTPUT_DIR) == {f"{other}.mp4"}


def test_zip_reports_missing_files(env):
    (config.OUTPUT_DIR / "a.mp4").write_bytes(b"video")

    buffer, missing = report_service.build_zip(["a"], ["mp4", "html"])

    assert zipfile.ZipFile(buffer).namelist() == ["a.mp4"]
    assert missing == ["a.html"]


def test_missing_file_path_returns_none(env):
    assert report_service.get_report_file({"debug_path": None}, "debug") is None
