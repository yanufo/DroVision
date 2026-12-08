"""Parts shared by every inspection type: inspection_reports and report_outputs.

Each type's module (row_queries, solar_queries) adds its details table.
"""

from mysql.connector import errorcode

# The columns of inspection_reports that every report list returns.
# r is inspection_reports, m is drone_models.
COMMON_COLUMNS = """
    r.id,
    r.report_name,
    r.uav_id,
    m.name AS drone_model,
    r.inspection_datetime,
    r.status,
    r.error_message,
    r.pipeline_run_id,
    r.triggered_at,
    r.input_path,
    r.created_at,
    r.updated_at
"""

DRONE_MODEL_JOIN = "JOIN drone_models AS m ON m.id = r.drone_model_id"


def insert_report(
    cursor,
    inspection_type,
    report_name,
    uav_id,
    drone_model,
    inspection_datetime,
    status,
    input_path,
):
    """Insert into inspection_reports and return the new ID.

    Raises IntegrityError if the name is taken or the drone model is not
    allowed for the inspection type.
    """
    cursor.execute(
        """
        INSERT INTO inspection_reports (
            inspection_type, report_name, uav_id, drone_model_id,
            inspection_datetime, status, input_path
        )
        VALUES (
            %s, %s, %s,
            (SELECT id FROM drone_models WHERE name = %s),
            %s, %s, %s
        )
        """,
        (
            inspection_type,
            report_name,
            uav_id,
            drone_model,
            inspection_datetime,
            status,
            input_path,
        ),
    )
    return cursor.lastrowid


def duplicate_key(error):
    """The name of the unique key an IntegrityError collided with, or None."""
    if error.errno != errorcode.ER_DUP_ENTRY:
        return None
    # "Duplicate entry 'x' for key 'table.key_name'"
    return str(error.msg).rstrip("'").rsplit("'", 1)[-1].rsplit(".", 1)[-1]


def save_outputs(cursor, report_id, outputs):
    """Record output paths, {kind: path}. A kind keeps one path; None is skipped."""
    for kind, path in outputs.items():
        if path is None:
            continue
        cursor.execute(
            """
            INSERT INTO report_outputs (report_id, kind, path)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE path = %s
            """,
            (report_id, kind, str(path), str(path)),
        )


def delete_outputs(cursor, report_id):
    cursor.execute("DELETE FROM report_outputs WHERE report_id = %s", (report_id,))
