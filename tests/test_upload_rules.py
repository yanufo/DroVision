"""The upload rules on their own, and POST /solar/reports/check and /row/reports/check."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend import config, row_service, solar_service, upload_rules
from backend.api.main import app
from tests.fakes import FakeSolarQueries, jpeg_bytes

client = TestClient(app)

DJI = {
    "mapping": {"DJI_0001.JPG": 10, "DJI_0002.JPG": 10},
    "thermal_eo": {"DJI_0003_V.JPG": 10, "DJI_0004_V.JPG": 10},
    "thermal_ir": {"DJI_0003_T.JPG": 10, "DJI_0004_T.JPG": 10},
}

LIMIT = 1000


def fields(problems):
    return [p["field"] for p in problems]


# ==================================================
# RULES
# ==================================================

@pytest.mark.parametrize("drone_model", ["DJI M4T", "DJI M4TD"])
def test_good_upload_has_no_problems(drone_model):
    assert upload_rules.solar_problems(drone_model, DJI, LIMIT) == []


def test_missing_datasets_are_named():
    problems = upload_rules.solar_problems("DJI M4TD", {"mapping": DJI["mapping"]}, LIMIT)
    assert fields(problems) == ["thermal_eo", "thermal_ir"]


@pytest.mark.parametrize("dataset, name", [
    ("mapping", "DJI_0009.png"),
    ("mapping", "M_9.xml"),
    ("thermal_ir", "IR_9.bin"),
    ("thermal_eo", "../x.jpg"),
    ("thermal_eo", ".hidden.jpg"),
])
def test_dji_wrong_files(dataset, name):
    files = {**DJI, dataset: {**DJI[dataset], name: 1}}
    problems = upload_rules.solar_problems("DJI M4TD", files, LIMIT)
    assert fields(problems) == [dataset]


def test_folder_limit():
    problems = upload_rules.solar_problems("DJI M4TD", DJI, 15)
    assert fields(problems) == ["mapping", "thermal_eo", "thermal_ir"]
    assert "at most" in problems[0]["detail"]


@pytest.mark.parametrize("extra", ["dji_0001.jpg", "DJI_0001.jpeg"])
def test_names_differing_in_case_or_extension(extra):
    files = {**DJI, "mapping": {**DJI["mapping"], extra: 1}}
    problems = upload_rules.solar_problems("DJI M4TD", files, LIMIT)
    assert fields(problems) == ["mapping"]
    assert "unique" in problems[0]["detail"]


def test_eo_and_ir_counts_must_match():
    files = {**DJI, "thermal_ir": {"DJI_0003_T.JPG": 10}}
    problems = upload_rules.solar_problems("DJI M4TD", files, LIMIT)
    assert fields(problems) == ["thermal_ir"]
    assert "has 2 images but" in problems[0]["detail"]


def test_dji_capture_numbers_must_match():
    files = {**DJI, "thermal_ir": {"DJI_0003_T.JPG": 10, "DJI_0005_T.JPG": 10}}
    problems = upload_rules.solar_problems("DJI M4TD", files, LIMIT)
    assert fields(problems) == ["thermal_ir"]
    assert "DJI_0004_V.JPG / DJI_0005_T.JPG" in problems[0]["detail"]


# ==================================================
# POST /solar/reports/check
# ==================================================

SOLAR_URL = "/api/v1/solar/reports"

SOLAR_REPORT = {
    "report_name": "20261126_meiji",
    "drone_model": "DJI M4TD",
    "inspection_site": "Meiji Solar Farm",
    "uav_id": "15001",
    "inspection_datetime": "2026-11-26T12:00:00",
}


@pytest.fixture
def solar_db(tmp_path, monkeypatch):
    db = FakeSolarQueries()
    monkeypatch.setattr(solar_service, "queries", db)
    monkeypatch.setattr(config, "SOLAR_DIR", tmp_path / "solar")
    return db


def as_list(files):
    return {
        dataset: [{"name": name, "size": size} for name, size in sizes.items()]
        for dataset, sizes in files.items()
    }


def solar_check(**body):
    response = client.post(f"{SOLAR_URL}/check", json=body)
    assert response.status_code == 200, response.text
    return response.json()["problems"]


def test_solar_check_passes(solar_db):
    assert solar_check(**SOLAR_REPORT, files=as_list(DJI)) == []


def test_solar_check_empty_form_names_every_field(solar_db):
    assert sorted(fields(solar_check())) == sorted([
        "report_name", "drone_model", "inspection_site", "uav_id",
        "inspection_datetime", "mapping", "thermal_eo", "thermal_ir",
    ])


def test_solar_check_problem_shape(solar_db):
    problems = solar_check(**{**SOLAR_REPORT, "report_name": "bad name"}, files=as_list(DJI))
    assert problems == [{
        "code": "invalid_request",
        "field": "report_name",
        "detail": problems[0]["detail"],
    }]


def test_solar_check_finds_taken_name(solar_db):
    client.post(SOLAR_URL, json=SOLAR_REPORT)
    problems = solar_check(**SOLAR_REPORT, files=as_list(DJI))
    assert problems[0]["detail"] == "A report with this name already exists."


def test_solar_check_unknown_drone_only_says_what_is_missing(solar_db):
    problems = solar_check(
        **{**SOLAR_REPORT, "drone_model": "Other"},
        files=as_list({"mapping": DJI["mapping"]}),
    )
    assert fields(problems) == ["drone_model", "thermal_eo", "thermal_ir"]


def test_solar_check_retry_counts_kept_files(solar_db):
    assert client.post(SOLAR_URL, json=SOLAR_REPORT).status_code == 201
    for dataset, sizes in DJI.items():
        client.post(
            f"{SOLAR_URL}/1/datasets/{dataset}/files",
            files=[("files", (name, upload_rules.JPEG_SIGNATURE)) for name in sizes],
        )
    solar_db.rows[1]["status"] = "Failed"

    # Only thermal IR is replaced, with one image: EO keeps its two.
    problems = solar_check(
        **SOLAR_REPORT,
        report_id=1,
        files=as_list({"thermal_ir": {"DJI_0003_T.JPG": 10}}),
    )

    assert fields(problems) == ["thermal_ir"]
    assert "has 2 images but" in problems[0]["detail"]


def test_solar_check_retry_needs_failed_report(solar_db):
    client.post(SOLAR_URL, json=SOLAR_REPORT)
    response = client.post(f"{SOLAR_URL}/check", json={**SOLAR_REPORT, "report_id": 1})
    assert response.status_code == 409


# ==================================================
# POST /row/reports/check
# ==================================================

ROW_URL = "/api/v1/row/reports"

ROW_REPORT = {
    "report_name": "line_7",
    "drone_model": "DrN-25",
    "uav_id": "7",
    "inspection_datetime": "2026-01-02T03:04:05",
    "safe_clearance": 15,
    "video": {"name": "a.mp4", "size": 100},
    "srt": {"name": "a.srt", "size": 1},
}


@pytest.fixture
def row_db(monkeypatch):
    queries = Mock()
    queries.find_taken.return_value = None
    monkeypatch.setattr(row_service, "queries", queries)
    return queries


def row_check(**body):
    response = client.post(f"{ROW_URL}/check", json=body)
    assert response.status_code == 200, response.text
    return response.json()["problems"]


def test_row_check_passes(row_db):
    assert row_check(**ROW_REPORT) == []
    row_db.find_taken.assert_called_once_with("line_7", "7_2026-01-02_030405_15")


def test_row_check_empty_form_names_every_field(row_db):
    assert sorted(fields(row_check())) == sorted([
        "report_name", "drone_model", "uav_id", "safe_clearance",
        "inspection_datetime", "video", "srt",
    ])
    row_db.find_taken.assert_not_called()


@pytest.mark.parametrize("field, value", [
    ("uav_id", "7a"),
    ("uav_id", "1234567890"),
    ("safe_clearance", 201),
    ("video", {"name": "a.mov", "size": 1}),
    ("srt", {"name": "a.txt", "size": 1}),
    ("drone_model", "DJI M4T"),
])
def test_row_check_invalid_field(row_db, field, value):
    assert fields(row_check(**{**ROW_REPORT, field: value})) == [field]


@pytest.mark.parametrize("taken, field", [
    ("report_name", "report_name"),
    ("filename", "inspection_datetime"),
])
def test_row_check_finds_duplicates(row_db, taken, field):
    row_db.find_taken.return_value = taken
    assert fields(row_check(**ROW_REPORT)) == [field]


# ==================================================
# LOCATIONS: WARNINGS, NOT PROBLEMS
# ==================================================

SITE = (34.7078, 137.2999)
RADIUS = 1000


def near(dlat=0.0, dlon=0.0, base=SITE):
    """A position about dlat x 111 km north and dlon x 92 km east of base."""
    return (base[0] + dlat, base[1] + dlon)


def same_site(n=5):
    return [near(dlat=i * 0.0005) for i in range(n)]  # within ~250 m


def codes(warnings):
    return [(w["code"], w["field"]) for w in warnings]


def test_same_site_gives_no_warning():
    locations = {d: same_site() for d in upload_rules.SOLAR_DATASETS}
    assert upload_rules.location_warnings(locations, RADIUS) == []


def test_distance_is_roughly_right():
    assert 4900 < upload_rules.distance_m(SITE, near(dlat=0.045)) < 5100


@pytest.mark.parametrize("dataset", list(upload_rules.SOLAR_DATASETS))
def test_one_folder_elsewhere_is_named(dataset):
    locations = {d: same_site() for d in upload_rules.SOLAR_DATASETS}
    locations[dataset] = [near(dlat=0.045, base=p) for p in same_site()]

    warnings = upload_rules.location_warnings(locations, RADIUS)

    assert codes(warnings) == [("location_mismatch", dataset)]
    assert "about 5.0 km from the other folders" in warnings[0]["detail"]
    assert "report may not make sense" in warnings[0]["detail"]


def test_three_places_give_one_warning():
    locations = {
        "mapping": same_site(),
        "thermal_eo": [near(dlat=0.05, base=p) for p in same_site()],
        "thermal_ir": [near(dlon=0.05, base=p) for p in same_site()],
    }
    assert codes(upload_rules.location_warnings(locations, RADIUS)) == [
        ("location_mismatch", None)
    ]


def test_folder_mixing_places_is_warned():
    locations = {d: same_site(10) for d in upload_rules.SOLAR_DATASETS}
    locations["mapping"] = same_site(7) + [near(dlat=0.1)] * 3

    assert codes(upload_rules.location_warnings(locations, RADIUS)) == [
        ("location_spread", "mapping")
    ]


def test_a_single_stray_image_is_tolerated():
    locations = {d: same_site(20) for d in upload_rules.SOLAR_DATASETS}
    locations["mapping"] = same_site(19) + [near(dlat=0.1)]
    assert upload_rules.location_warnings(locations, RADIUS) == []


def test_images_without_position_are_counted():
    locations = {d: same_site() for d in upload_rules.SOLAR_DATASETS}
    locations["thermal_ir"] = same_site(3) + [None, None]

    warnings = upload_rules.location_warnings(locations, RADIUS)

    assert codes(warnings) == [("location_unknown", "thermal_ir")]
    assert warnings[0]["detail"].startswith("2 of 5 images")


def test_folder_without_any_position_is_not_compared():
    locations = {d: same_site() for d in upload_rules.SOLAR_DATASETS}
    locations["mapping"] = [None] * 3
    assert codes(upload_rules.location_warnings(locations, RADIUS)) == [
        ("location_unknown", "mapping")
    ]


def test_no_locations_no_warnings():
    assert upload_rules.location_warnings({}, RADIUS) == []


def solar_check_result(**body):
    response = client.post(f"{SOLAR_URL}/check", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_solar_check_warns_but_does_not_stop(solar_db):
    locations = {
        "mapping": [near(dlat=0.045)] * 2,
        "thermal_eo": [SITE] * 2,
        "thermal_ir": [SITE] * 2,
    }

    result = solar_check_result(**SOLAR_REPORT, files=as_list(DJI), locations=locations)

    assert result["problems"] == []
    assert codes(result["warnings"]) == [("location_mismatch", "mapping")]


def test_solar_check_without_locations_has_no_warnings(solar_db):
    result = solar_check_result(**SOLAR_REPORT, files=as_list(DJI))
    assert result == {"problems": [], "warnings": []}


def test_solar_check_refuses_impossible_positions(solar_db):
    response = client.post(f"{SOLAR_URL}/check", json={
        **SOLAR_REPORT, "files": as_list(DJI), "locations": {"mapping": [[91, 0]]},
    })
    assert response.status_code in (400, 422)


def test_location_radius_comes_from_config(solar_db, monkeypatch):
    monkeypatch.setattr(config, "SOLAR_LOCATION_RADIUS_M", 10_000)
    locations = {
        "mapping": [near(dlat=0.045)] * 2,
        "thermal_eo": [SITE] * 2,
        "thermal_ir": [SITE] * 2,
    }
    result = solar_check_result(**SOLAR_REPORT, files=as_list(DJI), locations=locations)
    assert result["warnings"] == []


def test_solar_check_retry_compares_kept_folders(solar_db):
    """mapping keeps its images, taken ~5 km away: the server reads them."""
    assert client.post(SOLAR_URL, json=SOLAR_REPORT).status_code == 201
    elsewhere = jpeg_bytes(near(dlat=0.045))
    response = client.post(
        f"{SOLAR_URL}/1/datasets/mapping/files",
        files=[("files", (name, elsewhere)) for name in DJI["mapping"]],
    )
    assert response.status_code == 200, response.text
    solar_db.rows[1]["status"] = "Failed"

    thermal = {d: DJI[d] for d in ("thermal_eo", "thermal_ir")}
    result = solar_check_result(
        **SOLAR_REPORT,
        report_id=1,
        files=as_list(thermal),
        locations={d: [SITE] * 2 for d in thermal},
    )

    assert codes(result["warnings"]) == [("location_mismatch", "mapping")]


def test_solar_check_retry_replacing_folder_ignores_old_images(solar_db):
    """A dataset sent with files is being replaced: its old images do not count."""
    assert client.post(SOLAR_URL, json=SOLAR_REPORT).status_code == 201
    client.post(
        f"{SOLAR_URL}/1/datasets/mapping/files",
        files=[("files", ("DJI_0001.JPG", jpeg_bytes(near(dlat=0.045))))],
    )
    solar_db.rows[1]["status"] = "Failed"

    result = solar_check_result(
        **SOLAR_REPORT,
        report_id=1,
        files=as_list(DJI),
        locations={d: [SITE] * 2 for d in DJI},
    )

    assert result["warnings"] == []


# ==================================================
# RIGHT-OF-WAY FIELDS
# ==================================================

@pytest.mark.parametrize("uav_id, ok", [
    ("", True),          # missing is required_problems()' to say
    (None, True),
    ("007", True),
    ("123456789", True),
    ("1234567890", False),
    ("12a", False),
])
def test_uav_id_problems(uav_id, ok):
    assert (upload_rules.uav_id_problems(uav_id) == []) is ok


@pytest.mark.parametrize("clearance, ok", [
    (None, True),
    (0, True),
    (200, True),
    (-1, False),
    (201, False),
])
def test_safe_clearance_problems(clearance, ok):
    assert (upload_rules.safe_clearance_problems(clearance) == []) is ok


# ==================================================
# EMPTY FILES
# ==================================================

def test_empty_problems_names_only_empty_files():
    problems = upload_rules.empty_problems("mapping", "Mapping", {"a.jpg": 0, "b.jpg": 5})
    assert fields(problems) == ["mapping"]
    assert "1 empty file(s): a.jpg." in problems[0]["detail"]
    assert upload_rules.empty_problems("mapping", "Mapping", {"b.jpg": 5}) == []


def test_solar_problems_finds_empty_file():
    files = {**DJI, "thermal_eo": {"DJI_0003_V.JPG": 0, "DJI_0004_V.JPG": 10}}
    problems = upload_rules.solar_problems("DJI M4TD", files, LIMIT)
    assert fields(problems) == ["thermal_eo"]
    assert "empty file" in problems[0]["detail"]


@pytest.mark.parametrize("kind", ["video", "srt"])
def test_row_check_finds_empty_file(row_db, kind):
    body = {**ROW_REPORT, kind: {**ROW_REPORT[kind], "size": 0}}
    problems = row_check(**body)
    assert fields(problems) == [kind]
    assert "empty file" in problems[0]["detail"]
