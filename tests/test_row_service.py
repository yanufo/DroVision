import io
import json
import os
import zipfile
from datetime import datetime
from unittest.mock import Mock

import pytest

from backend import config, row_service
from backend.errors import DuplicateReportError, PipelineError, ValidationError

NAME = "7_2026-01-02_030405_15"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Temp directories plus fake database and Airflow."""
    fake = Mock()
    fake.queries.create_report.return_value = (1, None)
    fake.queries.get_report_by_id.return_value = stored()
    monkeypatch.setattr(row_service, "queries", fake.queries)
    monkeypatch.setattr(row_service, "airflow", fake.airflow)
    monkeypatch.setattr(row_service, "row_status_sync", fake.sync)
    monkeypatch.setattr(config, "INPUT_DIR", tmp_path / "in")
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "out")
    config.OUTPUT_DIR.mkdir()
    return fake


def stored(**values):
    """A report as row_queries.get_report_by_id returns it."""
    return {
        "id": 1,
        "filename": NAME,
        "status": "Completed",
        "pipeline_run_id": None,
        "created_at": None,
        **values,
    }


def create(**overrides):
    return row_service.create_report(**{
        "report_name": "line_7",
        "drone_model": "DrN-25",
        "uav_id": "7",
        "inspection_dt": datetime(2026, 1, 2, 3, 4, 5),
        "safe_clearance": 15,
        "video": io.BytesIO(b"video"),
        "srt": io.BytesIO(b"srt"),
        **overrides,
    })


def names(directory):
    return {path.name for path in directory.iterdir()}


def test_create(env):
    assert create() == 1

    saved = env.queries.create_report.call_args.kwargs
    assert (saved["report_name"], saved["drone_model"]) == ("line_7", "DrN-25")
    assert saved["filename"] == NAME
    assert (config.INPUT_DIR / f"{NAME}.mp4").read_bytes() == b"video"
    assert (config.INPUT_DIR / f"{NAME}.srt").read_bytes() == b"srt"
    assert (config.INPUT_DIR / f"{NAME}.dropbox").exists()


@pytest.mark.parametrize("field, value", [
    ("report_name", ""),
    ("report_name", "../x"),
    ("drone_model", "DJI M4TD"),
    ("drone_model", None),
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


@pytest.mark.parametrize("taken, message", [
    ("report_name", "name"),
    ("filename", "UAV ID"),
])
def test_create_rejects_duplicate(env, taken, message):
    env.queries.create_report.return_value = (None, taken)

    with pytest.raises(DuplicateReportError, match=message):
        create()

    # The database refused it, so nothing may reach the pipeline.
    assert not config.INPUT_DIR.exists()


def test_delete_removes_only_this_report(env):
    create()
    other = f"{NAME}0"
    (config.INPUT_DIR / f"{other}.mp4").touch()
    for name in (f"{NAME}.mp4", f"{NAME}.debug.mp4", f"{other}.mp4"):
        (config.OUTPUT_DIR / name).touch()
    env.queries.get_report_by_id.return_value = stored(pipeline_run_id="run-1")

    row_service.delete_report(1)

    env.airflow.stop_run.assert_called_once_with(
        dag_id="EGATWorkflowPipeline", dag_run_id="run-1"
    )
    env.queries.delete_report.assert_called_once_with(1)
    assert names(config.INPUT_DIR) == {f"{other}.mp4"}
    assert names(config.OUTPUT_DIR) == {f"{other}.mp4"}


@pytest.mark.parametrize("status, found, stopped", [
    ("Queued", {"dag_run_id": "run-2"}, "run-2"),
    ("Processing", None, None),
    ("Completed", {"dag_run_id": "run-2"}, None),
])
def test_delete_looks_up_an_unrecorded_run(env, status, found, stopped):
    env.queries.get_report_by_id.return_value = stored(status=status)
    env.sync.find_run.return_value = found

    row_service.delete_report(1)

    if stopped:
        env.airflow.stop_run.assert_called_once_with(
            dag_id="EGATWorkflowPipeline", dag_run_id=stopped
        )
    else:
        env.airflow.stop_run.assert_not_called()
    env.queries.delete_report.assert_called_once_with(1)


def test_delete_fails_when_airflow_is_unreachable(env):
    env.queries.get_report_by_id.return_value = stored(status="Processing")
    env.sync.find_run.side_effect = PipelineError("down")

    with pytest.raises(PipelineError):
        row_service.delete_report(1)

    env.queries.delete_report.assert_not_called()


def test_debug_video_found_through_the_pipeline_json(env, tmp_path):
    debug = tmp_path / "upload" / "Debug"
    debug.mkdir(parents=True)
    (debug / "b.mp4").touch()
    (debug / "a.mp4").touch()
    config.INPUT_DIR.mkdir()
    (config.INPUT_DIR / "a.json").write_text(
        json.dumps({"vp_upload_path": str(tmp_path / "upload" / "video.mp4")})
    )

    assert row_service.find_report_file(report(), "debug") == debug / "a.mp4"


def test_debug_video_found_in_logs_after_the_run(env):
    def logged(run, when):
        debug = config.INPUT_DIR / "Logs" / "15001" / "2026-12-08" / run / "Debug"
        debug.mkdir(parents=True)
        path = debug / "a.mp4"
        path.touch()
        os.utime(path, (when, when))
        return path

    logged("2026-12-08-13-42-54", 1000)
    newest = logged("2026-12-08-15-00-00", 2000)
    (newest.parent / "other.mp4").touch()

    assert row_service.find_report_file(report(), "debug") == newest


def test_failed_save_leaves_nothing_behind(env):
    class BrokenUpload(io.BytesIO):
        def read(self, *args):
            raise OSError("disk full")

    with pytest.raises(OSError):
        create(srt=BrokenUpload(b"srt"))

    env.queries.delete_report.assert_called_once_with(1)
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


@pytest.mark.parametrize("kind", ["video", "srt"])
def test_create_rejects_empty_file(env, kind):
    with pytest.raises(ValidationError, match="empty file"):
        create(**{kind: io.BytesIO(b"")})

    env.queries.create_report.assert_not_called()
    assert not config.INPUT_DIR.exists() or names(config.INPUT_DIR) == set()
