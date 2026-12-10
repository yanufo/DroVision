"""Migrations and queries on a real MySQL server.

The tests DELETE the drovision_db schema, so they need a throwaway server. They
only use TEST_DB_HOST, TEST_DB_PORT, TEST_DB_USER and TEST_DB_PASSWORD, never
the application's own DB_* settings, and are skipped without TEST_DB_HOST.
"""

import os
from datetime import date, datetime

import pytest
from mysql.connector import IntegrityError

from database import notification_queries, reference_queries, row_queries, solar_queries
from database.connection import get_connection
from database.migrate import run_migrations

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DB_HOST"),
    reason="needs a throwaway MySQL server",
)

WHEN = datetime(2026, 1, 2, 23, 59)


def execute(*statements):
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    rows = None
    for statement in statements:
        cursor.execute(statement)
        rows = cursor.fetchall() if cursor.with_rows else None
    conn.commit()
    conn.close()
    return rows


@pytest.fixture(autouse=True)
def database(monkeypatch):
    """An empty drovision_db, as the MySQL container creates it, migrated."""
    monkeypatch.setenv("DB_HOST", os.environ["TEST_DB_HOST"])
    monkeypatch.setenv("DB_PORT", os.getenv("TEST_DB_PORT", "3306"))
    monkeypatch.setenv("DB_USER", os.getenv("TEST_DB_USER", "root"))
    monkeypatch.setenv("DB_PASSWORD", os.environ["TEST_DB_PASSWORD"])
    # Connect without a database to recreate it.
    monkeypatch.setenv("DB_NAME", "")
    execute("DROP DATABASE IF EXISTS drovision_db", "CREATE DATABASE drovision_db")
    monkeypatch.setenv("DB_NAME", "drovision_db")
    assert run_migrations() == [
        "001_initial_schema.sql",
        "002_notifications.sql",
        "003_remove_solar_drn25.sql",
    ]


def create_row(name="r1", uav_id="7", clearance=5, drone_model="DrN-25", when=WHEN):
    filename = f"{uav_id}_{when:%Y-%m-%d_%H%M%S}_{clearance}"
    return row_queries.create_report(
        report_name=name,
        drone_model=drone_model,
        uav_id=uav_id,
        inspection_datetime=when,
        safe_clearance=clearance,
        filename=filename,
        input_path=f"/in/{filename}",
    )


def create_solar(name="a", **overrides):
    return solar_queries.create_report(**{
        "report_name": name,
        "uav_id": "15001",
        "inspection_datetime": WHEN,
        "drone_model": "DJI M4TD",
        "inspection_site": "Meiji Solar Farm",
        "input_path": f"/data/solar/{name}",
        **overrides,
    })


def count(table):
    return execute(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]


def test_migrations_run_once():
    assert run_migrations() == []


def test_drone_models_per_inspection_type():
    assert reference_queries.get_drone_models("row") == ["DrN-25"]
    assert reference_queries.get_drone_models("solar") == ["DJI M4T", "DJI M4TD"]
    assert reference_queries.get_drone_models("wind") == []


@pytest.mark.parametrize("drone_model", ["DJI M4TD", "Unknown"])
def test_row_refuses_other_drone_models(drone_model):
    with pytest.raises(IntegrityError):
        create_row(drone_model=drone_model)
    assert count("inspection_reports") == 0


# DrN-25 is refused until the Solar pipeline can decode its thermal data
@pytest.mark.parametrize("drone_model", ["Other", "DrN-25"])
def test_solar_refuses_other_drone_models(drone_model):
    with pytest.raises(IntegrityError):
        create_solar(drone_model=drone_model)


def test_row_create_and_read():
    report_id, taken = create_row(uav_id="007")
    assert taken is None

    report = row_queries.get_report_by_id(report_id)
    assert report["report_name"] == "r1"
    assert report["filename"] == "007_2026-01-02_235900_5"
    assert (report["uav_id"], report["drone_model"]) == ("007", "DrN-25")
    assert (report["status"], report["safe_clearance_distance"]) == ("Queued", 5)
    assert report["report_path"] is None
    assert report["created_at"] and report["updated_at"]


def test_row_uniqueness():
    create_row("r1")

    # Same report name
    assert create_row("r1", clearance=6) == (None, "report_name")
    # Same UAV, date/time and clearance, so the same pipeline filename
    assert create_row("r2") == (None, "filename")
    # Any difference is enough
    assert create_row("r3", clearance=6)[1] is None
    assert count("inspection_reports") == 2


def test_row_find_taken_matches_create():
    create_row("r1")
    filename = f"7_{WHEN:%Y-%m-%d_%H%M%S}_5"

    assert row_queries.find_taken("r1", "other") == "report_name"
    assert row_queries.find_taken("r2", filename) == "filename"
    assert row_queries.find_taken("r2", "other") is None


def test_solar_name_taken():
    report_id = create_solar("a")
    create_row("b")

    assert solar_queries.name_taken("a")
    assert not solar_queries.name_taken("a", exclude_id=report_id)
    # Names are unique per inspection type
    assert not solar_queries.name_taken("b")


def test_report_names_are_unique_per_inspection_type():
    create_row("same")
    assert create_solar("same") is not None


def test_row_delete_cascades():
    report_id, _ = create_row()
    row_queries.save_report_files(report_id, "/r.html", "/v.mp4", None)

    row_queries.delete_report(report_id)

    assert count("inspection_reports") == 0
    assert count("row_report_details") == 0
    assert count("report_outputs") == 0


def test_row_status_sync_queries():
    first, _ = create_row("a", clearance=1)
    second, _ = create_row("b", clearance=2)
    third, _ = create_row("c", clearance=3)
    row_queries.update_status(second, "Processing", None)
    row_queries.update_status(third, "Completed", "run-3")

    unfinished = row_queries.get_unfinished_reports()
    assert [(r["id"], r["status"], r["pipeline_run_id"]) for r in unfinished] == [
        (first, "Queued", None),
        (second, "Processing", None),
    ]
    assert unfinished[1]["created_at"] is not None

    row_queries.update_status(second, "Completed", "run-2")
    row_queries.save_report_files(second, "/a.html", "/a.mp4", None)
    row_queries.save_report_files(second, "/r.html", "/v.mp4", "/d.mp4")

    report = row_queries.get_report_by_id(second)
    assert (report["status"], report["pipeline_run_id"]) == ("Completed", "run-2")
    assert (report["report_path"], report["video_path"], report["debug_path"]) == (
        "/r.html", "/v.mp4", "/d.mp4",
    )
    assert count("report_outputs") == 3
    assert [r["id"] for r in row_queries.get_unfinished_reports()] == [first]

    row_queries.update_status(first, "Failed", None, "No run.")
    assert row_queries.get_report_by_id(first)["error_message"] == "No run."


def test_status_check_constraint():
    report_id, _ = create_row()
    with pytest.raises(Exception):
        row_queries.update_status(report_id, "Done", None)


def test_row_filters_and_sorting():
    create_row("old", clearance=10)
    create_row("b_1", clearance=3)
    create_row("bx1", clearance=20)
    row_queries.update_status(2, "Completed", None)

    def names(**filters):
        return [r["report_name"] for r in row_queries.get_reports(**filters)]

    assert names() == ["bx1", "b_1", "old"]
    assert names(sort="safe_clearance_distance", order="asc") == ["b_1", "old", "bx1"]
    assert names(sort="report_name", order="asc") == ["b_1", "bx1", "old"]
    assert names(search="b_") == ["b_1"]
    assert names(search="900_20") == ["bx1"]  # matches the filename
    assert names(statuses=["Completed"]) == ["b_1"]
    assert names(drone_models=["DrN-25"]) == ["bx1", "b_1", "old"]
    assert names(drone_models=["DJI M4T"]) == []
    assert names(uav_ids=["8"]) == []
    assert names(clearance_min=10, clearance_max=10) == ["old"]
    assert len(names(date_from=date(2026, 1, 2), date_to=date(2026, 1, 2))) == 3
    assert names(date_to=date(2026, 1, 1)) == []

    # Solar reports never show up here
    create_solar("solar_one")
    assert len(names()) == 3
    assert row_queries.get_statuses([4]) == []


def test_solar_lifecycle():
    report_id = create_solar()
    assert create_solar() is None

    assert solar_queries.claim_for_processing(report_id, "run-1", WHEN)
    assert not solar_queries.claim_for_processing(report_id, "run-2", WHEN)
    assert not solar_queries.delete_unsubmitted(report_id)

    solar_queries.update_status(report_id, "other-run", "Failed", "no")
    assert solar_queries.get_statuses([report_id]) == [{"id": report_id, "status": "Queued"}]

    solar_queries.update_status(report_id, "run-1", "Completed", None, "/r.html")
    solar_queries.update_status(report_id, "run-1", "Failed", "too late")
    report = solar_queries.get_report(report_id)
    assert (report["status"], report["output_path"]) == ("Completed", "/r.html")
    assert (report["drone_model"], report["inspection_site"]) == (
        "DJI M4TD", "Meiji Solar Farm",
    )
    assert report["triggered_at"] == WHEN


def test_solar_retry_clears_the_old_report():
    report_id = create_solar()
    solar_queries.claim_for_processing(report_id, "run-1", WHEN)
    solar_queries.update_status(report_id, "run-1", "Failed", "broken")
    assert solar_queries.get_report(report_id)["error_message"] == "broken"

    execute(
        f"INSERT INTO report_outputs (report_id, kind, path) "
        f"VALUES ({report_id}, 'report', '/old.html')"
    )
    assert solar_queries.claim_for_processing(report_id, "run-2", WHEN)

    report = solar_queries.get_report(report_id)
    assert (report["status"], report["error_message"], report["output_path"]) == (
        "Queued", None, None,
    )


def failed_solar(name="a"):
    report_id = create_solar(name)
    solar_queries.claim_for_processing(report_id, "run-1", WHEN)
    solar_queries.update_status(report_id, "run-1", "Failed", "broken")
    return report_id


def update_solar(report_id, name="b", **overrides):
    return solar_queries.update_details(**{
        "report_id": report_id,
        "report_name": name,
        "uav_id": "42",
        "inspection_datetime": WHEN,
        "drone_model": "DJI M4T",
        "inspection_site": "Toyota",
        "input_path": f"/data/solar/{name}",
        **overrides,
    })


def test_solar_failed_report_can_be_changed():
    report_id = failed_solar()

    assert update_solar(report_id) is True

    report = solar_queries.get_report(report_id)
    assert report["report_name"] == "b"
    assert report["uav_id"] == "42"
    assert report["drone_model"] == "DJI M4T"
    assert report["inspection_site"] == "Toyota"
    assert report["input_path"] == "/data/solar/b"
    assert report["status"] == "Failed"
    # Saving the same values again is no error
    assert update_solar(report_id) is True


def test_solar_change_to_taken_name():
    create_solar("taken")
    report_id = failed_solar()

    assert update_solar(report_id, "taken") is None
    assert solar_queries.get_report(report_id)["report_name"] == "a"


def test_solar_only_failed_report_can_be_changed():
    report_id = create_solar()

    assert update_solar(report_id) is False
    assert solar_queries.get_report(report_id)["report_name"] == "a"


def test_discard_frees_the_name():
    assert solar_queries.delete_unsubmitted(create_solar())
    assert execute("SELECT * FROM solar_report_details") == []
    assert create_solar() is not None


def test_solar_filters():
    create_solar("a")
    create_solar("b", uav_id="2", drone_model="DJI M4T", inspection_site="Toyota")

    def names(**filters):
        return [r["report_name"] for r in solar_queries.get_reports(**filters)]

    assert names() == ["b", "a"]
    assert names(search="toyo") == ["b"]
    assert names(drone_models=["DJI M4TD"]) == ["a"]
    assert names(uav_ids=["2"], statuses=["Uploading"]) == ["b"]
    assert names(sort="report_name", order="asc") == ["a", "b"]
    assert names(sort="drone_model", order="asc") == ["b", "a"]


@pytest.mark.parametrize("status", ["Uploading", "Queued", "Processing", "Completed"])
def test_solar_delete_in_any_status(status):
    report_id = create_solar()
    if status != "Uploading":
        solar_queries.claim_for_processing(report_id, "run-1", WHEN)
    if status in ("Processing", "Completed"):
        solar_queries.update_status(report_id, "run-1", status, None, "/r.html")

    solar_queries.delete_report(report_id)

    assert solar_queries.get_report(report_id) is None
    assert count("solar_report_details") == 0
    assert count("report_outputs") == 0


def test_solar_delete_leaves_row_reports_alone():
    row_id, _ = create_row()
    solar_queries.delete_report(row_id)
    assert row_queries.get_report_by_id(row_id) is not None


def notifications():
    return [
        (n["inspection_type"], n["report_name"], n["status"], n["message"], n["is_read"])
        for n in notification_queries.get_recent(10)
    ]


def test_finished_reports_are_notified_once():
    row_id, _ = create_row("r")
    row_queries.update_status(row_id, "Processing", "run-1")
    row_queries.update_status(row_id, "Failed", "run-1", "Check the .srt file.")
    # Finished reports are not updated again
    row_queries.update_status(row_id, "Completed", "run-1")

    solar_id = create_solar("s")
    solar_queries.claim_for_processing(solar_id, "run-1", WHEN)
    solar_queries.update_status(solar_id, "run-1", "Processing")
    solar_queries.update_status(solar_id, "run-1", "Completed", None, "/r.html")
    solar_queries.update_status(solar_id, "run-1", "Failed", "too late")

    assert row_queries.get_report_by_id(row_id)["status"] == "Failed"
    assert notifications() == [
        ("solar", "s", "Completed", None, False),
        ("row", "r", "Failed", "Check the .srt file.", False),
    ]
    assert notification_queries.count_unread() == 2


def test_mark_read_up_to_an_id():
    first = create_solar("a")
    second = create_solar("b")
    for report_id in (first, second):
        solar_queries.claim_for_processing(report_id, "run-1", WHEN)
        solar_queries.update_status(report_id, "run-1", "Failed", "broken")

    older = notification_queries.get_recent(10)[1]["id"]
    notification_queries.mark_read(older)

    assert [n[4] for n in notifications()] == [False, True]
    assert notification_queries.count_unread() == 1


def test_notifications_go_with_the_report():
    report_id = create_solar()
    solar_queries.claim_for_processing(report_id, "run-1", WHEN)
    solar_queries.update_status(report_id, "run-1", "Failed", "broken")

    solar_queries.delete_report(report_id)

    assert count("notifications") == 0
