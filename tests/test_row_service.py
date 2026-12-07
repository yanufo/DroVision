import io
import zipfile
from datetime import datetime
from unittest.mock import Mock

import pytest

from backend import config, row_service
from backend.errors import DuplicateReportError, ValidationError

NAME = "7_2026-01-02_030405_15"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Temp directories plus fake database and Airflow."""
    fake = Mock()
    fake.queries.has_processing_report.return_value = False
    fake.queries.has_duplicate_report.return_value = False
    fake.queries.create_report.return_value = 1
    monkeypatch.setattr(row_service, "queries", fake.queries)
    monkeypatch.setattr(row_service, "airflow", fake.airflow)
    monkeypatch.setattr(config, "INPUT_DIR", tmp_path / "in")
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "out")
    config.OUTPUT_DIR.mkdir()
    return fake


def create(**overrides):
    return row_service.create_report(**{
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

    row_service.delete_report(1)

    env.airflow.stop_airflow_run.assert_called_once_with(
        dag_id="EGATWorkflowPipeline", dag_run_id="run-1"
    )
    env.queries.delete_from_database.assert_called_once_with(1)
    assert names(config.INPUT_DIR) == {f"{other}.mp4"}
    assert names(config.OUTPUT_DIR) == {f"{other}.mp4"}


def test_failed_save_leaves_nothing_behind(env):
    class BrokenUpload(io.BytesIO):
        def read(self, *args):
            raise OSError("disk full")

    with pytest.raises(OSError):
        create(srt=BrokenUpload())

    env.queries.delete_from_database.assert_called_once_with(1)
    assert names(config.INPUT_DIR) == set()


def report(**paths):
    return {
        "filename": "a",
        "report_path": None,
        "video_path": None,
        "debug_path": None,
        **paths,
    }


def test_zip_reports_missing_files(env):
    (config.OUTPUT_DIR / "a.mp4").write_bytes(b"video")
    env.queries.get_report_by_id.return_value = report()

    path, missing = row_service.build_zip([1], ["video", "report"])

    assert zipfile.ZipFile(path).namelist() == ["a.mp4"]
    assert missing == ["a.html"]
    path.unlink()


def test_recorded_path_wins_over_output_directory(env, tmp_path):
    recorded = tmp_path / "elsewhere.mp4"
    recorded.touch()
    (config.OUTPUT_DIR / "a.mp4").touch()

    assert row_service.find_report_file(
        report(video_path=str(recorded)), "video"
    ) == recorded


def test_missing_file_returns_none(env):
    assert row_service.find_report_file(report(), "debug") is None
