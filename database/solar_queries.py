"""Solar reports: inspection_reports joined with solar_report_details.

The only output is the HTML report, kept in report_outputs as kind 'report'.
"""

from mysql.connector import IntegrityError

from database.connection import transaction
from database.filters import Filter, order_by
from database.notification_queries import add_if_finished
from database.report_queries import (
    COMMON_COLUMNS,
    DRONE_MODEL_JOIN,
    delete_outputs,
    duplicate_key,
    insert_report,
    save_outputs,
)

SELECT = f"""
    SELECT
        {COMMON_COLUMNS},
        d.inspection_site,
        o.path AS output_path
    FROM inspection_reports AS r
    JOIN solar_report_details AS d ON d.report_id = r.id
    {DRONE_MODEL_JOIN}
    LEFT JOIN report_outputs AS o ON o.report_id = r.id AND o.kind = 'report'
"""

SORT_COLUMNS = {
    "created": "r.id",
    "report_name": "r.report_name",
    "inspection_site": "d.inspection_site",
    "drone_model": "m.name",
    "uav_id": "r.uav_id",
    "inspection_datetime": "r.inspection_datetime",
    "status": "r.status",
}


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
    where.add_any_of("m.name", drone_models)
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
            report_id = insert_report(
                cursor,
                inspection_type="solar",
                report_name=report_name,
                uav_id=uav_id,
                drone_model=drone_model,
                inspection_datetime=inspection_datetime,
                status="Uploading",
                input_path=input_path,
            )
            cursor.execute(
                """
                INSERT INTO solar_report_details (report_id, inspection_site)
                VALUES (%s, %s)
                """,
                (report_id, inspection_site),
            )
            return report_id
    except IntegrityError as error:
        if duplicate_key(error) == "unique_report_name":
            return None
        raise


def name_taken(report_name, exclude_id=None):
    """Whether another Solar report has this name."""
    with transaction() as cursor:
        cursor.execute(
            """
            SELECT 1 FROM inspection_reports
            WHERE inspection_type = 'solar' AND report_name = %s AND id <> %s
            """,
            (report_name, exclude_id or 0),
        )
        return cursor.fetchone() is not None


def update_details(
    report_id,
    report_name,
    uav_id,
    inspection_datetime,
    drone_model,
    inspection_site,
    input_path,
):
    """Change the inspection information of a Failed report.

    Returns None if the report name is taken, False if the report is no
    longer Failed, else True.
    """
    try:
        with transaction() as cursor:
            cursor.execute(
                """
                UPDATE inspection_reports
                SET report_name = %s,
                    uav_id = %s,
                    drone_model_id = (SELECT id FROM drone_models WHERE name = %s),
                    inspection_datetime = %s,
                    input_path = %s
                WHERE id = %s
                  AND inspection_type = 'solar'
                  AND status = 'Failed'
                """,
                (report_name, uav_id, drone_model, inspection_datetime, input_path, report_id),
            )
            # rowcount counts changed rows only, so check the status separately.
            cursor.execute(
                """
                SELECT 1 FROM inspection_reports
                WHERE id = %s AND inspection_type = 'solar' AND status = 'Failed'
                """,
                (report_id,),
            )
            if cursor.fetchone() is None:
                return False
            cursor.execute(
                "UPDATE solar_report_details SET inspection_site = %s WHERE report_id = %s",
                (inspection_site, report_id),
            )
            return True
    except IntegrityError as error:
        if duplicate_key(error) == "unique_report_name":
            return None
        raise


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
                error_message = NULL
            WHERE id = %s
              AND inspection_type = 'solar'
              AND status IN ('Uploading', 'Failed')
            """,
            (run_id, triggered_at, report_id),
        )
        claimed = cursor.rowcount == 1
        if claimed:
            # The report of an earlier attempt
            delete_outputs(cursor, report_id)
        return claimed


def update_status(report_id, run_id, status, error_message=None, output_path=None):
    """Record the progress of a run. Does nothing if the run is finished or replaced.

    Reaching Completed or Failed adds a notification.
    """
    with transaction() as cursor:
        cursor.execute(
            """
            UPDATE inspection_reports
            SET status = %s, error_message = %s
            WHERE id = %s
              AND pipeline_run_id = %s
              AND status IN ('Queued', 'Processing')
            """,
            (status, error_message, report_id, run_id),
        )
        if cursor.rowcount == 1:
            save_outputs(cursor, report_id, {"report": output_path})
            add_if_finished(cursor, report_id, status, error_message)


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


def delete_report(report_id):
    """Delete a report in any status. Details and outputs go with it (CASCADE)."""
    with transaction() as cursor:
        cursor.execute(
            "DELETE FROM inspection_reports WHERE id = %s AND inspection_type = 'solar'",
            (report_id,),
        )
