"""Migrations and queries on a real MySQL server.

The tests DELETE the row_database schema, so they need a throwaway server. They
only use TEST_DB_HOST, TEST_DB_PORT, TEST_DB_USER and TEST_DB_PASSWORD, never
the application's own DB_* settings, and are skipped without TEST_DB_HOST.
"""

import os
from datetime import date, datetime
from pathlib import Path

import pytest

from database import row_queries, solar_queries
from database.connection import get_connection
from database.migrate import run_migrations, split_statements

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DB_HOST"),
    reason="needs a throwaway MySQL server",
)

INIT_SQL = Path(__file__).resolve().parent.parent / "database" / "init.sql"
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


def insert_row_report(name, clearance=5, status="Queued"):
    """The same columns as before the migration."""
    execute(f"""
        INSERT INTO reports
            (filename, uav_id, inspection_datetime, safe_clearance_distance, status)
        VALUES ('{name}', 7, '{WHEN}', {clearance}, '{status}')
    """)


@pytest.fixture(autouse=True)
def database(monkeypatch):
    """A database as it was before migrations existed, with one old report."""
    monkeypatch.setenv("DB_HOST", os.environ["TEST_DB_HOST"])
    monkeypatch.setenv("DB_PORT", os.getenv("TEST_DB_PORT", "3306"))
    monkeypatch.setenv("DB_USER", os.getenv("TEST_DB_USER", "root"))
    monkeypatch.setenv("DB_PASSWORD", os.environ["TEST_DB_PASSWORD"])
    monkeypatch.setenv("DB_NAME", "row_database")
    execute("DROP DATABASE row_database", *split_statements(INIT_SQL.read_text()))
    insert_row_report("old", clearance=10)
    assert run_migrations() == ["001_inspection_reports.sql"]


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


def test_migrations_run_once():
    assert run_migrations() == []


def test_old_row_reports_survive():
    report = row_queries.get_report_by_id(1)

    assert (report["filename"], report["status"]) == ("old", "Queued")
    assert report["created_at"] is None


def test_row_dag_statements_still_work():
    insert_row_report("new")
    execute(
        "UPDATE reports SET status = 'Completed', dag_run_id = 'x' WHERE id = 2",
        "INSERT INTO report_files (report_id, report_path, video_path) "
        "VALUES (2, '/r.html', '/v.mp4')",
    )

    report = row_queries.get_report_by_id(2)
    assert (report["status"], report["report_path"]) == ("Completed", "/r.html")
    assert report["created_at"] and report["updated_at"]


def test_row_status_sync_queries():
    insert_row_report("new", status="Processing")
    insert_row_report("done", status="Completed")

    unfinished = row_queries.get_unfinished_reports()
    assert [(r["id"], r["status"], r["dag_run_id"]) for r in unfinished] == [
        (1, "Queued", None),
        (2, "Processing", None),
    ]
    assert unfinished[1]["created_at"] is not None

    row_queries.update_status(2, "Completed", "run-2")
    row_queries.save_report_files(2, "/a.html", "/a.mp4", None)
    row_queries.save_report_files(2, "/r.html", "/v.mp4", "/d.mp4")

    report = row_queries.get_report_by_id(2)
    assert (report["status"], report["report_path"], report["debug_path"]) == (
        "Completed", "/r.html", "/d.mp4",
    )
    assert row_queries.get_all_dag_run_id(2) == "run-2"
    assert execute("SELECT COUNT(*) AS n FROM report_files")[0]["n"] == 1
    assert [r["id"] for r in row_queries.get_unfinished_reports()] == [1]


def test_row_filters_and_sorting():
    insert_row_report("b_1", clearance=3, status="Completed")
    insert_row_report("bx1", clearance=20)

    def names(**filters):
        return [r["filename"] for r in row_queries.get_reports(**filters)]

    assert names() == ["bx1", "b_1", "old"]
    assert names(sort="safe_clearance_distance", order="asc") == ["b_1", "old", "bx1"]
    assert names(search="b_") == ["b_1"]
    assert names(statuses=["Completed"]) == ["b_1"]
    assert names(uav_ids=[8]) == []
    assert names(clearance_min=10, clearance_max=10) == ["old"]
    assert len(names(date_from=date(2026, 1, 2), date_to=date(2026, 1, 2))) == 3
    assert names(date_to=date(2026, 1, 1)) == []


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
    assert report["triggered_at"] == WHEN


def test_discard_frees_the_name():
    assert solar_queries.delete_unsubmitted(create_solar())
    assert execute("SELECT * FROM solar_report_details") == []
    assert create_solar() is not None


def test_solar_filters():
    create_solar("a")
    create_solar("b", uav_id="2", drone_model="Other", inspection_site="Toyota")

    def names(**filters):
        return [r["report_name"] for r in solar_queries.get_reports(**filters)]

    assert names() == ["b", "a"]
    assert names(search="toyo") == ["b"]
    assert names(drone_models=["DJI M4TD"]) == ["a"]
    assert names(uav_ids=["2"], statuses=["Uploading"]) == ["b"]
    assert names(sort="report_name", order="asc") == ["a", "b"]
