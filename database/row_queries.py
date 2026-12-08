from database.connection import get_connection
from database.filters import Filter, order_by


SORT_COLUMNS = {
    "created": "id",
    "filename": "filename",
    "uav_id": "uav_id",
    "inspection_datetime": "inspection_datetime",
    "safe_clearance_distance": "safe_clearance_distance",
    "status": "status",
}


def get_reports(
    search=None,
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
    where.add_search(["filename"], search)
    where.add_any_of("uav_id", uav_ids)
    where.add_any_of("status", statuses)
    where.add_dates("inspection_datetime", date_from, date_to)
    where.add("safe_clearance_distance >= %s", clearance_min)
    where.add("safe_clearance_distance <= %s", clearance_max)

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute(
        f"""
        SELECT
            id,
            filename,
            uav_id,
            inspection_datetime,
            safe_clearance_distance,
            status,
            created_at,
            updated_at
        FROM row_database.reports
        {where.where()}
        {order_by(SORT_COLUMNS, sort, order, "id")}
        """,
        tuple(where.params),
    )

    reports = cursor.fetchall()

    cursor.close()
    conn.close()

    return reports


def get_reports_status_by_ids(report_ids):

    if not report_ids:
        return []

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    placeholders = ", ".join(
        ["%s"] * len(report_ids)
    )

    query = f"""
        SELECT
            id,
            status
        FROM row_database.reports
        WHERE id IN ({placeholders})
    """

    cursor.execute(
        query,
        tuple(report_ids),
    )

    reports = cursor.fetchall()

    cursor.close()
    conn.close()

    return reports


def get_report_by_id(report_id):

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute(
        """
        SELECT
            r.id,
            r.filename,
            r.uav_id,
            r.inspection_datetime,
            r.safe_clearance_distance,
            r.status,
            r.created_at,
            r.updated_at,
            rf.report_path,
            rf.video_path,
            rf.debug_path
        FROM row_database.reports AS r
        LEFT JOIN row_database.report_files AS rf
            ON r.id = rf.report_id
        WHERE r.id = %s
        """,
        (report_id,),
    )

    report = cursor.fetchone()

    cursor.close()
    conn.close()

    return report


def get_all_dag_run_id(report_id):

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute(
        """
        SELECT dag_run_id
        FROM row_database.reports
        WHERE id = %s
        """,
        (report_id,),
    )

    result = cursor.fetchone()

    cursor.close()
    conn.close()

    if result:
        return result["dag_run_id"]

    return None


def get_all_filename(report_id):

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute(
        """
        SELECT filename
        FROM row_database.reports
        WHERE id = %s
        """,
        (report_id,),
    )

    result = cursor.fetchone()

    cursor.close()
    conn.close()

    if result:
        return result["filename"]

    return None


def delete_from_database(report_id):

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        DELETE FROM row_database.report_files
        WHERE report_id = %s
        """,
        (report_id,),
    )

    conn.commit()

    cursor.execute(
            """
            DELETE FROM row_database.reports
            WHERE id = %s
            """,
            (report_id,),
        )
    conn.commit()

    cursor.close()
    conn.close()


def create_report(
    filename,
    uav_id,
    inspection_datetime,
    safe_clearance,
    status,
):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO row_database.reports (
            filename,
            uav_id,
            inspection_datetime,
            safe_clearance_distance,
            status
        )
        VALUES (%s, %s, %s, %s, %s)
    """, (
        filename,
        uav_id,
        inspection_datetime,
        safe_clearance,
        status,
    ))

    conn.commit()

    report_id = cursor.lastrowid

    cursor.close()
    conn.close()

    return report_id


def has_duplicate_report(filename):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT EXISTS (
            SELECT 1
            FROM row_database.reports
            WHERE filename = %s
        )
    """, (filename,))

    result = cursor.fetchone()[0]

    cursor.close()
    conn.close()

    return bool(result)


# ==================================================
# STATUS SYNC (backend/row_status_sync.py)
# ==================================================

def get_unfinished_reports():

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("""
        SELECT id, filename, status, dag_run_id, created_at
        FROM row_database.reports
        WHERE status IN ('Queued', 'Processing')
        ORDER BY id
    """)

    reports = cursor.fetchall()

    cursor.close()
    conn.close()

    return reports


def update_status(report_id, status, dag_run_id):

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE row_database.reports
        SET status = %s,
            dag_run_id = %s
        WHERE id = %s
    """, (status, dag_run_id, report_id))

    conn.commit()

    cursor.close()
    conn.close()


def save_report_files(report_id, report_path, video_path, debug_path):
    """Record the output paths. A report keeps one row; it is replaced."""

    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            DELETE FROM row_database.report_files
            WHERE report_id = %s
        """, (report_id,))

        cursor.execute("""
            INSERT INTO row_database.report_files
                (report_id, report_path, video_path, debug_path)
            VALUES (%s, %s, %s, %s)
        """, (report_id, report_path, video_path, debug_path))

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()
