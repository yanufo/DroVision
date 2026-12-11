"""Solar endpoints and service, with a fake database and fake Airflow."""

import json
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient
from urllib3.exceptions import MaxRetryError, NewConnectionError, ProtocolError

from backend import airflow, config, solar_service, upload_rules
from backend.api.main import app
from tests.fakes import FakeResponse, FakeSolarQueries, jpeg_bytes

URL = "/api/v1/solar/reports"
NAME = "20261126_meiji"
REPORT = {
    "report_name": NAME,
    "drone_model": "DJI M4TD",
    "inspection_site": "Meiji Solar Farm",
    "uav_id": "15001",
    "inspection_datetime": "2026-11-26T12:00:00",
}
COUNTS = {"mapping": 2, "thermal_eo": 1, "thermal_ir": 1}

client = TestClient(app)

# A JPEG as far as the upload can tell: its first bytes.
J = upload_rules.JPEG_SIGNATURE


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    db = FakeSolarQueries()
    monkeypatch.setattr(solar_service, "queries", db)
    monkeypatch.setattr(config, "SOLAR_DIR", tmp_path / "solar")
    return db


@pytest.fixture(autouse=True)
def http(monkeypatch):
    """The HTTP call to Airflow."""
    http = Mock(return_value=FakeResponse(200, {}))
    monkeypatch.setattr(airflow.requests, "request", http)
    return http


def create(**overrides):
    return client.post(URL, json={**REPORT, **overrides})


def upload(dataset, *names, content=J + b"im"):  # 5 bytes
    return client.post(
        f"{URL}/1/datasets/{dataset}/files",
        files=[("files", (name, content)) for name in names],
    )


def submit(counts=COUNTS):
    return client.post(f"{URL}/1/submit", json={"expected_files": counts})


def create_and_upload():
    assert create().status_code == 201
    assert upload("mapping", "DJI_0001.JPG").json() == {"file_count": 1}
    assert upload("mapping", "DJI_0002.JPG").json() == {"file_count": 2}
    upload("thermal_eo", "DJI_0003_V.JPG")
    upload("thermal_ir", "DJI_0003_T.JPG")


def test_complete_submission(http):
    create_and_upload()
    http.assert_not_called()

    response = submit()

    assert response.status_code == 202
    assert response.json()["status"] == "Queued"
    root = config.SOLAR_DIR / NAME
    files = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}
    assert files == {
        "report_metadata.json",
        "mapping/DJI_0001.JPG",
        "mapping/DJI_0002.JPG",
        "thermal/EO/DJI_0003_V.JPG",
        "thermal/IR/DJI_0003_T.JPG",
    }
    assert json.loads((root / "report_metadata.json").read_text()) == {
        "drone_model": "DJI M4TD",
        "UAV_ID": "15001",
        "report_name": NAME,
        "inspection_site": "Meiji Solar Farm",
        "inspection_datetime": "2026-11-26_120000",
        "inspection_scope": {"mapping": "True", "thermal": "True"},
    }


def test_trigger_request(http, db):
    create_and_upload()
    submit()

    method, url = http.call_args.args
    assert method == "POST"
    assert url.endswith("/api/v1/dags/SolarPreprocessingPipeline/dagRuns")
    assert http.call_args.kwargs["json"] == {
        "dag_run_id": db.rows[1]["pipeline_run_id"],
        "conf": {"report_name": NAME},
    }


def test_responses_hide_internal_fields():
    create_and_upload()

    for body in (submit().json(), client.get(f"{URL}/1").json(), client.get(URL).json()[0]):
        assert not {"input_path", "output_path", "pipeline_run_id"} & set(body)


@pytest.mark.parametrize("drone_model", ["DJI M4T", "DJI M4TD"])
def test_allowed_drone_models(drone_model, db):
    assert create(drone_model=drone_model).status_code == 201


# DrN-25 is refused until the Solar pipeline can decode its thermal data
@pytest.mark.parametrize("drone_model", ["DJI M3T", "dji m4td", "DrN-25", "Other"])
def test_other_drone_models_are_refused(drone_model, db):
    response = create(drone_model=drone_model)

    assert response.status_code == 400
    assert "DJI M4T, DJI M4TD" in response.json()["detail"]
    assert "DrN-25" not in response.json()["detail"]
    assert not db.rows


@pytest.mark.parametrize("name", [
    "../x", "a/b", "a b", ".hidden", "-a", "a.b", "a\\b", "é", "x" * 101, "a\nb",
])
def test_invalid_report_name(name, db):
    assert create(report_name=name).status_code in (400, 422)
    assert not db.rows


@pytest.mark.parametrize("field", REPORT)
def test_parameters_are_required(field):
    assert create(**{field: " "}).status_code == 422


def test_duplicate_name():
    create()

    response = create()

    assert response.status_code == 409
    assert response.json()["code"] == "duplicate_report"


def test_existing_folder_is_not_touched(db):
    existing = config.SOLAR_DIR / NAME / "mapping"
    existing.mkdir(parents=True)
    (existing / "old.jpg").write_bytes(b"old")

    assert create().status_code == 409
    assert (existing / "old.jpg").read_bytes() == b"old"
    assert not db.rows


def test_folders_take_permissions_of_base_folder():
    config.SOLAR_DIR.mkdir()
    config.SOLAR_DIR.chmod(0o777)
    create()

    for folder in (NAME, f"{NAME}/mapping", f"{NAME}/thermal", f"{NAME}/thermal/IR"):
        assert (config.SOLAR_DIR / folder).stat().st_mode & 0o777 == 0o777


# python-multipart may shorten names with slashes, so test the rule itself too.
@pytest.mark.parametrize("name", [
    "../a.jpg", "..\\a.jpg", "/a.jpg", ".a.jpg", "a.exe", "a", "", "a\0.jpg",
    "a.png", "a.tiff", "a.bin",
])
def test_invalid_filename(name):
    with pytest.raises(solar_service.ValidationError):
        upload_rules.raise_first(
            upload_rules.solar_file_problems("mapping", "DJI M4TD", [name])
        )


@pytest.mark.parametrize("dataset, name, drone_model, status", [
    ("mapping", "a.JPEG", "DJI M4T", 200),
    ("thermal_ir", "a.jpg", "DJI M4TD", 200),
    ("thermal_ir", "a.bin", "DJI M4TD", 400),
    ("thermal_ir", "a.png", "DJI M4TD", 400),
    ("thermal_ir", "a.bin", "DJI M4T", 400),
    ("mapping", "a.xml", "DJI M4T", 400),
])
def test_file_types_per_dataset_and_drone(dataset, name, drone_model, status):
    create(drone_model=drone_model)
    assert upload(dataset, name).status_code == status


@pytest.fixture
def small_limit(monkeypatch):
    """A folder may hold 10 bytes."""
    monkeypatch.setattr(config, "SOLAR_MAX_FOLDER_BYTES", 10)


def test_folder_over_the_limit_is_refused(small_limit):
    create()

    response = upload("mapping", "a.jpg", "b.jpg", content=J + b"456")

    assert response.status_code == 400
    assert "at most" in response.json()["detail"]
    assert not list((config.SOLAR_DIR / NAME / "mapping").iterdir())


def test_folder_limit_counts_earlier_uploads(small_limit):
    create()

    assert upload("mapping", "a.jpg", content=J + b"456").status_code == 200
    assert upload("mapping", "b.jpg", content=J + b"456").status_code == 400


def test_folder_limit_does_not_count_replaced_files(small_limit):
    create()
    upload("mapping", "a.jpg", content=J + b"456")

    assert upload("mapping", "a.jpg", content=J + b"4567890").status_code == 200


def test_folder_limit_is_per_dataset(small_limit):
    create()
    upload("mapping", "a.jpg", content=J + b"4567890")

    assert upload("thermal_eo", "b.jpg", content=J + b"4567890").status_code == 200


def test_one_bad_file_rejects_the_request():
    create()

    assert upload("mapping", "a.jpg", "notes.txt").status_code == 400
    assert not list((config.SOLAR_DIR / NAME / "mapping").iterdir())


def test_unknown_dataset():
    create()
    assert upload("other", "a.jpg").status_code == 422


def test_uploading_again_replaces_the_file():
    create()
    upload("mapping", "a.jpg", content=J + b"first")

    assert upload("mapping", "a.jpg", content=J + b"second").json() == {"file_count": 1}
    assert (config.SOLAR_DIR / NAME / "mapping/a.jpg").read_bytes() == J + b"second"


@pytest.mark.parametrize("counts", [{**COUNTS, "mapping": 3}, None])
def test_incomplete_upload_is_not_processed(http, db, counts):
    create_and_upload()

    assert submit(counts).status_code == 400
    assert db.rows[1]["status"] == "Uploading"
    http.assert_not_called()


def test_empty_dataset_is_not_processed(http):
    create()
    upload("mapping", "a.jpg", "b.jpg")

    assert submit().status_code == 400
    http.assert_not_called()


def test_second_submit_is_refused(http):
    create_and_upload()
    submit()

    response = submit()

    assert (response.status_code, response.json()["code"]) == (409, "invalid_state")
    assert http.call_count == 1


def test_simultaneous_submit_is_refused(http, db, monkeypatch):
    create_and_upload()
    monkeypatch.setattr(db, "claim_for_processing", lambda *args: False)

    assert submit().status_code == 409
    http.assert_not_called()


def refused():
    return requests.ConnectionError(
        MaxRetryError(None, "/", NewConnectionError(None, "refused"))
    )


@pytest.mark.parametrize("outcome", [refused(), FakeResponse(404), FakeResponse(401)])
def test_failed_trigger_can_be_retried(http, db, outcome):
    create_and_upload()
    http.side_effect = [outcome]

    response = submit()

    assert (response.status_code, response.json()["code"]) == (502, "pipeline_error")
    assert db.rows[1]["status"] == "Failed"
    assert db.rows[1]["error_message"]

    http.side_effect = None
    assert client.post(f"{URL}/1/submit", json={}).status_code == 202
    assert db.rows[1]["status"] == "Queued"
    assert db.rows[1]["error_message"] is None


@pytest.mark.parametrize("outcome", [
    requests.ReadTimeout(),
    requests.ConnectionError(ProtocolError("reset")),
    FakeResponse(503),
    FakeResponse(409),
])
def test_unknown_trigger_outcome_stays_queued(http, db, outcome):
    """solar_status_sync finds out whether the run exists."""
    create_and_upload()
    http.side_effect = [outcome]

    assert submit().status_code == 202
    assert db.rows[1]["status"] == "Queued"


def test_files_are_locked_after_submit():
    create_and_upload()
    submit()

    assert upload("mapping", "late.jpg").status_code == 409


def test_discard():
    create_and_upload()

    assert client.delete(f"{URL}/1").status_code == 204
    assert not (config.SOLAR_DIR / NAME).exists()
    assert create().status_code == 201


def test_submitted_report_cannot_be_discarded():
    create_and_upload()
    submit()

    response = client.delete(f"{URL}/1", params={"unsubmitted_only": "true"})

    assert response.status_code == 409
    assert (config.SOLAR_DIR / NAME / "mapping/DJI_0001.JPG").exists()


def stop_calls(http):
    """(DAG ID, run ID) of every run that was stopped."""
    return [
        tuple(call.args[1].split("/dags/")[1].split("/dagRuns/"))
        for call in http.call_args_list
        if call.args[0] == "PATCH"
    ]


@pytest.mark.parametrize("status, stops", [
    ("Uploading", False),
    ("Queued", True),
    ("Processing", True),
    ("Completed", False),
    ("Failed", False),
])
def test_delete_in_any_status(http, db, status, stops):
    create_and_upload()
    if status != "Uploading":
        submit()
    db.rows[1]["status"] = status
    run_id = db.rows[1]["pipeline_run_id"]

    assert client.delete(f"{URL}/1").status_code == 204

    assert not db.rows
    assert not (config.SOLAR_DIR / NAME).exists()
    expected = [("SolarPreprocessingPipeline", run_id)] if stops else []
    assert stop_calls(http) == expected
    assert create().status_code == 201


def test_delete_stops_the_running_processing_run(http, db, monkeypatch):
    monkeypatch.setattr(config, "SOLAR_PROCESSING_DAG_ID", "SolarProcessing")
    create_and_upload()
    submit()
    db.rows[1]["status"] = "Processing"
    run_id = db.rows[1]["pipeline_run_id"]

    def airflow_api(method, url, **kwargs):
        if method == "GET" and url.endswith("/dags/SolarProcessing/dagRuns"):
            return FakeResponse(200, {"dag_runs": [
                {"dag_run_id": "old", "state": "success", "start_date": None,
                 "conf": {"report_name": "other"}},
                {"dag_run_id": "second", "state": "running", "start_date": None,
                 "conf": {"report_name": NAME}},
            ]})
        return FakeResponse(200, {})

    http.side_effect = airflow_api

    assert client.delete(f"{URL}/1").status_code == 204
    assert stop_calls(http) == [
        ("SolarPreprocessingPipeline", run_id),
        ("SolarProcessing", "second"),
    ]


def test_delete_keeps_everything_when_airflow_is_unreachable(http, db):
    create_and_upload()
    submit()
    db.rows[1]["status"] = "Processing"
    http.side_effect = requests.ConnectionError("down")

    response = client.delete(f"{URL}/1")

    assert response.status_code == 502
    assert 1 in db.rows
    assert (config.SOLAR_DIR / NAME / "mapping/DJI_0001.JPG").exists()


def test_archive(db, tmp_path):
    import io
    import zipfile

    create()
    create(report_name="second")
    html = tmp_path / "Report.html"
    html.write_text("<h1>ok</h1>")
    db.rows[1]["output_path"] = str(html)

    response = client.post(f"{URL}/archive", json={"report_ids": [1, 2]})

    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.read(f"{NAME}.html") == b"<h1>ok</h1>"
    assert archive.namelist() == [f"{NAME}.html"]
    assert response.headers["x-missing-files"] == "second.html"


def test_archive_needs_reports():
    assert client.post(f"{URL}/archive", json={"report_ids": []}).status_code == 422


def test_html_report(db, tmp_path):
    create()
    missing = client.get(f"{URL}/1/files/report")
    html = tmp_path / "result.html"
    html.write_text("<h1>ok</h1>")
    db.rows[1]["output_path"] = str(html)

    assert missing.status_code == 404
    assert missing.json()["detail"] == "The HTML report is not available."
    assert client.get(f"{URL}/1/files/report").text == "<h1>ok</h1>"


def test_statuses():
    create()
    response = client.get(f"{URL}/statuses", params={"ids": [1, 99]})
    assert response.json() == [{"id": 1, "status": "Uploading"}]


@pytest.mark.parametrize("method, path", [
    ("GET", "/99"),
    ("DELETE", "/99"),
    ("GET", "/99/files/report"),
])
def test_not_found(method, path):
    assert client.request(method, URL + path).status_code == 404


def test_upload_refused_when_disk_is_full(monkeypatch):
    assert create().status_code == 201
    monkeypatch.setattr(config, "STORAGE_FLOOR_BYTES", 10**18)

    response = upload("mapping", "DJI_0001.JPG")

    assert response.status_code == 507
    assert response.json()["code"] == "insufficient_storage"
    assert not list((config.SOLAR_DIR / NAME / "mapping").iterdir())


# ==================================================
# CHANGING A FAILED REPORT BEFORE RETRYING
# ==================================================

def create_failed(db):
    create_and_upload()
    submit()
    db.rows[1].update(status="Failed", error_message="Mapping data could not be used.")


def test_files_summary():
    create_and_upload()

    assert client.get(f"{URL}/1/files").json() == {
        "mapping": {"file_count": 2, "total_size": 10},
        "thermal_eo": {"file_count": 1, "total_size": 5},
        "thermal_ir": {"file_count": 1, "total_size": 5},
    }


def test_failed_report_can_be_changed(db):
    create_failed(db)
    changes = {**REPORT, "report_name": "renamed", "inspection_site": "Other Farm",
               "uav_id": "42"}

    response = client.patch(f"{URL}/1", json=changes)

    assert response.status_code == 200
    assert response.json()["report_name"] == "renamed"
    assert response.json()["inspection_site"] == "Other Farm"
    assert not (config.SOLAR_DIR / NAME).exists()
    assert (config.SOLAR_DIR / "renamed/mapping/DJI_0001.JPG").exists()
    assert db.rows[1]["input_path"] == str(config.SOLAR_DIR / "renamed")


def test_changed_report_is_retried_with_its_new_information(http, db):
    create_failed(db)
    client.patch(f"{URL}/1", json={**REPORT, "report_name": "renamed"})

    assert client.post(f"{URL}/1/submit", json={}).status_code == 202

    metadata = json.loads((config.SOLAR_DIR / "renamed/report_metadata.json").read_text())
    assert metadata["report_name"] == "renamed"
    assert http.call_args.kwargs["json"]["conf"] == {"report_name": "renamed"}


def test_failed_report_cannot_change_to_drn25(db):
    create_failed(db)

    response = client.patch(f"{URL}/1", json={**REPORT, "drone_model": "DrN-25"})

    assert response.status_code == 400
    assert response.json()["field"] == "drone_model"
    assert db.rows[1]["drone_model"] == REPORT["drone_model"]
    assert db.rows[1]["status"] == "Failed"


def test_rename_to_taken_name_is_refused(db):
    create_failed(db)
    assert create(report_name="taken").status_code == 201

    response = client.patch(f"{URL}/1", json={**REPORT, "report_name": "taken"})

    assert (response.status_code, response.json()["code"]) == (409, "duplicate_report")
    assert (config.SOLAR_DIR / NAME / "mapping/DJI_0001.JPG").exists()
    assert db.rows[1]["report_name"] == NAME


def test_rename_refused_by_database_restores_folder(db, monkeypatch):
    create_failed(db)
    monkeypatch.setattr(db, "update_details", lambda *args, **kwargs: None)

    response = client.patch(f"{URL}/1", json={**REPORT, "report_name": "renamed"})

    assert response.status_code == 409
    assert (config.SOLAR_DIR / NAME / "mapping/DJI_0001.JPG").exists()
    assert not (config.SOLAR_DIR / "renamed").exists()


@pytest.mark.parametrize("status", ["Uploading", "Queued", "Processing", "Completed"])
def test_only_failed_report_can_be_changed(db, status):
    create_and_upload()
    db.rows[1]["status"] = status

    response = client.patch(f"{URL}/1", json={**REPORT, "uav_id": "42"})

    assert (response.status_code, response.json()["code"]) == (409, "invalid_state")


def test_invalid_change_is_refused(db):
    create_failed(db)

    assert client.patch(f"{URL}/1", json={**REPORT, "report_name": "../x"}).status_code == 400
    assert client.patch(f"{URL}/1", json={**REPORT, "drone_model": "Other"}).status_code == 400


def test_dataset_of_failed_report_can_be_replaced(http, db):
    create_failed(db)

    assert client.delete(f"{URL}/1/datasets/mapping/files").status_code == 204
    assert upload("mapping", "NEW_1.JPG").json() == {"file_count": 1}

    response = submit({**COUNTS, "mapping": 1})

    assert response.status_code == 202
    mapping = config.SOLAR_DIR / NAME / "mapping"
    assert sorted(p.name for p in mapping.iterdir()) == ["NEW_1.JPG"]
    assert (config.SOLAR_DIR / NAME / "thermal/EO/DJI_0003_V.JPG").exists()


def test_retry_with_wrong_counts_is_refused(http, db):
    create_failed(db)
    client.delete(f"{URL}/1/datasets/mapping/files")
    upload("mapping", "NEW_1.JPG")
    http.reset_mock()

    assert submit().status_code == 400
    assert db.rows[1]["status"] == "Failed"
    http.assert_not_called()


@pytest.mark.parametrize("status", ["Queued", "Processing", "Completed"])
def test_dataset_cannot_be_cleared_while_submitted(db, status):
    create_and_upload()
    submit()
    db.rows[1]["status"] = status

    assert client.delete(f"{URL}/1/datasets/mapping/files").status_code == 409
    assert (config.SOLAR_DIR / NAME / "mapping/DJI_0001.JPG").exists()


# ==================================================
# JPEG CONTENT
# ==================================================

@pytest.mark.parametrize("content", [b"\x89PNG\r\n\x1a\n", b"just text"])
def test_file_named_jpg_that_is_not_jpeg_is_refused(content):
    create()

    response = upload("thermal_ir", "DJI_0003_T.JPG", content=content)

    assert response.status_code == 400
    assert "not JPEG images: DJI_0003_T.JPG" in response.json()["detail"]
    assert not list((config.SOLAR_DIR / NAME / "thermal/IR").iterdir())


def test_empty_file_is_refused_as_empty():
    create()

    response = upload("thermal_ir", "DJI_0003_T.JPG", content=b"")

    assert response.status_code == 400
    assert "1 empty file(s): DJI_0003_T.JPG" in response.json()["detail"]
    assert response.json()["field"] == "thermal_ir"
    assert not list((config.SOLAR_DIR / NAME / "thermal/IR").iterdir())


def test_one_fake_jpeg_rejects_the_whole_batch():
    create()

    response = client.post(f"{URL}/1/datasets/mapping/files", files=[
        ("files", ("DJI_0001.JPG", jpeg_bytes())),
        ("files", ("DJI_0002.JPG", b"not an image")),
    ])

    assert response.status_code == 400
    assert not list((config.SOLAR_DIR / NAME / "mapping").iterdir())


def test_real_jpeg_is_saved_whole():
    create()
    image = jpeg_bytes()

    assert upload("mapping", "DJI_0001.JPG", content=image).status_code == 200
    assert (config.SOLAR_DIR / NAME / "mapping/DJI_0001.JPG").read_bytes() == image


def test_wrong_name_is_reported_before_content():
    create()
    response = upload("mapping", "notes.txt", content=b"text")
    assert "accepts only" in response.json()["detail"]
