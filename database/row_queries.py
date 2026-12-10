"""Right-of-Way reports: inspection_reports joined with row_report_details.

filename is the name the pipeline works with (row_report_details.pipeline_filename).
report_name is entered by the user and only displayed for now.
"""

from mysql.connector import IntegrityError

from database.connection import transaction
from database.filters import Filter, order_by
from database.notification_queries import add_if_finished
from database.report_queries import (
    COMMON_COLUMNS,
    DRONE_MODEL_JOIN,
    duplicate_key,
    insert_report,
    save_outputs,
)

SELECT = f"""
    SELECT
        {COMMON_COLUMNS},
        d.pipeline_filename AS filename,
        d.safe_clearance_distance
    FROM inspection_reports AS r
    JOIN row_report_details AS d ON d.report_id = r.id
    {DRONE_MODEL_JOIN}
"""

SORT_COLUMNS = {
    "created": "r.id",
    "report_name": "r.report_name",
    "filename": "d.pipeline_filename",
    "drone_model": "m.name",
    "uav_id": "r.uav_id",
    "inspection_datetime": "r.inspection_datetime",
    "safe_clearance_distance": "d.safe_clearance_distance",
    "status": "r.status",
}


def get_reports(
    search=None,
    drone_models=None,
    uav_ids=None,
    statuses=None,
    date_from=None,
    date_to=None,
    clearance_min=None,
    clearance_max=None,
    sort="created",
    order="desc",
):
    where = Filter()
    where.add("r.inspection_type = %s", "row")
    where.add_search(["r.report_name", "d.pipeline_filename"], search)
    where.add_any_of("m.name", drone_models)
    where.add_any_of("r.uav_id", uav_ids)
    where.add_any_of("r.status", statuses)
    where.add_dates("r.inspection_datetime", date_from, date_to)
    where.add("d.safe_clearance_distance >= %s", clearance_min)
    where.add("d.safe_clearance_distance <= %s", clearance_max)

    with transaction() as cursor:
        cursor.execute(
            f"{SELECT} {where.where()} {order_by(SORT_COLUMNS, sort, order, 'r.id')}",
            tuple(where.params),
        )
        return cursor.fetchall()


def get_report_by_id(report_id):
    """The report with its output paths (report_path, video_path, debug_path)."""
    with transaction() as cursor:
        cursor.execute(
            f"""
            SELECT
                x.*,
                o_report.path AS report_path,
                o_video.path AS video_path,
                o_debug.path AS debug_path
            FROM ({SELECT} WHERE r.inspection_type = 'row' AND r.id = %s) AS x
            LEFT JOIN report_outputs AS o_report
                ON o_report.report_id = x.id AND o_report.kind = 'report'
            LEFT JOIN report_outputs AS o_video
                ON o_video.report_id = x.id AND o_video.kind = 'video'
            LEFT JOIN report_outputs AS o_debug
                ON o_debug.report_id = x.id AND o_debug.kind = 'debug'
            """,
            (report_id,),
        )
        return cursor.fetchone()


def get_statuses(report_ids):
    if not report_ids:
        return []

    where = Filter()
    where.add("inspection_type = %s", "row")
    where.add_any_of("id", report_ids)

    with transaction() as cursor:
        cursor.execute(
            f"SELECT id, status FROM inspection_reports {where.where()}",
            tuple(where.params),
        )
        return cursor.fetchall()


def find_taken(report_name, filename):
    """"report_name" or "filename" if another report has it, else None.

    The same answer create_report() would give, without creating anything.
    """
    with transaction() as cursor:
        cursor.execute(
            """
            SELECT 1 FROM inspection_reports
            WHERE inspection_type = 'row' AND report_name = %s
            """,
            (report_name,),
        )
        if cursor.fetchone() is not None:
            return "report_name"
        cursor.execute(
            "SELECT 1 FROM row_report_details WHERE pipeline_filename = %s",
            (filename,),
        )
        if cursor.fetchone() is not None:
            return "filename"
    return None


def create_report(
    report_name,
    drone_model,
    uav_id,
    inspection_datetime,
    safe_clearance,
    filename,
    input_path,
):
    """Return (new ID, None), or (None, "report_name" or "filename") if taken."""
    try:
        with transaction() as cursor:
            report_id = insert_report(
                cursor,
                inspection_type="row",
                report_name=report_name,
                uav_id=uav_id,
                drone_model=drone_model,
                inspection_datetime=inspection_datetime,
                # row_status_sync moves it on once Airflow has a run for it.
                status="Queued",
                input_path=input_path,
            )
            cursor.execute(
                """
                INSERT INTO row_report_details (
                    report_id, safe_clearance_distance, pipeline_filename
                )
                VALUES (%s, %s, %s)
                """,
                (report_id, safe_clearance, filename),
            )
            return report_id, None
    except IntegrityError as error:
        key = duplicate_key(error)
        if key == "unique_report_name":
            return None, "report_name"
        if key == "unique_pipeline_filename":
            return None, "filename"
        raise


def delete_report(report_id):
    """Details and outputs go with it (ON DELETE CASCADE)."""
    with transaction() as cursor:
        cursor.execute(
            "DELETE FROM inspection_reports WHERE id = %s AND inspection_type = 'row'",
            (report_id,),
        )


# ==================================================
# STATUS SYNC (backend/row_status_sync.py)
# ==================================================

def get_unfinished_reports():
    return get_reports(statuses=["Queued", "Processing"], sort="created", order="asc")


def update_status(report_id, status, pipeline_run_id, error_message=None):
    """Record the progress of a run. Does nothing if the report is finished.

    Reaching Completed or Failed adds a notification.
    """
    with transaction() as cursor:
        cursor.execute(
            """
            UPDATE inspection_reports
            SET status = %s,
                pipeline_run_id = %s,
                error_message = %s
            WHERE id = %s
              AND inspection_type = 'row'
              AND status IN ('Queued', 'Processing')
            """,
            (status, pipeline_run_id, error_message, report_id),
        )
        if cursor.rowcount == 1:
            add_if_finished(cursor, report_id, status, error_message)


def save_report_files(report_id, report_path, video_path, debug_path):
    """Record the output paths. A kind keeps one path; it is replaced."""
    with transaction() as cursor:
        save_outputs(cursor, report_id, {
            "report": report_path,
            "video": video_path,
            "debug": debug_path,
        })
