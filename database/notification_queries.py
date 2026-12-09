"""notifications: a report reached Completed or Failed.

Notifications are added by the status updates in row_queries and
solar_queries, in the same transaction as the status change.
"""

from database.connection import transaction

FINAL_STATUSES = ("Completed", "Failed")


def add_if_finished(cursor, report_id, status, message=None):
    """Record a notification if status is Completed or Failed."""
    if status not in FINAL_STATUSES:
        return
    cursor.execute(
        """
        INSERT INTO notifications (report_id, inspection_type, report_name, status, message)
        SELECT id, inspection_type, report_name, %s, %s
        FROM inspection_reports
        WHERE id = %s
        """,
        (status, message if status == "Failed" else None, report_id),
    )


def get_recent(limit):
    """The newest notifications first."""
    with transaction() as cursor:
        cursor.execute(
            """
            SELECT id, report_id, inspection_type, report_name, status, message,
                   created_at, read_at IS NOT NULL AS is_read
            FROM notifications
            ORDER BY id DESC
            LIMIT %s
            """,
            (limit,),
        )
        rows = cursor.fetchall()
    for row in rows:
        row["is_read"] = bool(row["is_read"])
    return rows


def count_unread():
    with transaction() as cursor:
        cursor.execute("SELECT COUNT(*) AS n FROM notifications WHERE read_at IS NULL")
        return cursor.fetchone()["n"]


def mark_read(up_to_id):
    """Mark notifications up to this ID as read. Newer ones stay unread."""
    with transaction() as cursor:
        cursor.execute(
            """
            UPDATE notifications
            SET read_at = UTC_TIMESTAMP()
            WHERE read_at IS NULL AND id <= %s
            """,
            (up_to_id,),
        )
