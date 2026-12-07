"""Solar reports: inspection_reports joined with solar_report_details."""

from contextlib import contextmanager

from mysql.connector import IntegrityError

from database.connection import get_connection
from database.filters import Filter, order_by

SELECT = """
    SELECT
        r.id,
        r.report_name,
        r.uav_id,
        r.inspection_datetime,
        d.drone_model,
        d.inspection_site,
        r.status,
        r.error_message,
        r.pipeline_run_id,
        r.triggered_at,
        r.input_path,
        r.output_path,
        r.created_at,
        r.updated_at
    FROM inspection_reports AS r
    JOIN solar_report_details AS d ON d.report_id = r.id
"""

SORT_COLUMNS = {
    "created": "r.id",
    "report_name": "r.report_name",
    "inspection_site": "d.inspection_site",
    "drone_model": "d.drone_model",
    "uav_id": "r.uav_id",
    "inspection_datetime": "r.inspection_datetime",
    "status": "r.status",
}


@contextmanager
def transaction():
    """Yield a cursor. Commits at the end; an exception rolls everything back."""
    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        yield cursor
        conn.commit()
    finally:
        # Closing without a commit rolls back.
        conn.close()


def get_reports(
    search=None,
    drone_models=None,
    uav_ids=None,
    statuses=None,
    date_from=None,
    date_to=None,
    sort="created",
    order="desc",
):
    where = Filter()
    where.add("r.inspection_type = %s", "solar")
    where.add_search(["r.report_name", "d.inspection_site"], search)
    where.add_any_of("d.drone_model", drone_models)
    where.add_any_of("r.uav_id", uav_ids)
    where.add_any_of("r.status", statuses)
    where.add_dates("r.inspection_datetime", date_from, date_to)

    with transaction() as cursor:
        cursor.execute(
            f"{SELECT} {where.where()} {order_by(SORT_COLUMNS, sort, order, 'r.id')}",
            tuple(where.params),
        )
        return cursor.fetchall()


def get_report(report_id):
    with transaction() as cursor:
        cursor.execute(
            f"{SELECT} WHERE r.inspection_type = 'solar' AND r.id = %s",
            (report_id,),
        )
        return cursor.fetchone()


def get_statuses(report_ids):
    if not report_ids:
        return []

    where = Filter()
    where.add("inspection_type = %s", "solar")
    where.add_any_of("id", report_ids)

    with transaction() as cursor:
        cursor.execute(
            f"SELECT id, status FROM inspection_reports {where.where()}",
            tuple(where.params),
        )
        return cursor.fetchall()


def create_report(
    report_name,
    uav_id,
    inspection_datetime,
    drone_model,
    inspection_site,
    input_path,
):
    """Return the new ID, or None if the report name is taken."""
    try:
        with transaction() as cursor:
            cursor.execute(
                """
                INSERT INTO inspection_reports (
                    inspection_type, report_name, uav_id,
                    inspection_datetime, status, input_path
                )
                VALUES ('solar', %s, %s, %s, 'Uploading', %s)
                """,
                (report_name, uav_id, inspection_datetime, input_path),
            )
            report_id = cursor.lastrowid
            cursor.execute(
                """
                INSERT INTO solar_report_details (
                    report_id, drone_model, inspection_site
                )
                VALUES (%s, %s, %s)
                """,
                (report_id, drone_model, inspection_site),
            )
            return report_id
    except IntegrityError:
        return None


def claim_for_processing(report_id, run_id, triggered_at):
    """Mark the report Queued. Returns False if it was already submitted.

    A single UPDATE, so only one of several simultaneous submits succeeds.
    """
    with transaction() as cursor:
        cursor.execute(
            """
            UPDATE inspection_reports
            SET status = 'Queued',
                pipeline_run_id = %s,
                triggered_at = %s,
                error_message = NULL,
                output_path = NULL
            WHERE id = %s
              AND inspection_type = 'solar'
              AND status IN ('Uploading', 'Failed')
            """,
            (run_id, triggered_at, report_id),
        )
        return cursor.rowcount == 1


def update_status(report_id, run_id, status, error_message=None, output_path=None):
    """Record the progress of a run. Does nothing if the run is finished or replaced."""
    with transaction() as cursor:
        cursor.execute(
            """
            UPDATE inspection_reports
            SET status = %s, error_message = %s, output_path = %s
            WHERE id = %s
              AND pipeline_run_id = %s
              AND status IN ('Queued', 'Processing')
            """,
            (status, error_message, output_path, report_id, run_id),
        )


def delete_unsubmitted(report_id):
    """Returns False if the report has been submitted."""
    with transaction() as cursor:
        cursor.execute(
            """
            DELETE FROM inspection_reports
            WHERE id = %s AND inspection_type = 'solar' AND status = 'Uploading'
            """,
            (report_id,),
        )
        return cursor.rowcount == 1
