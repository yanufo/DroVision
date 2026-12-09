"""Notifications under the bell, called by backend/api/notifications.py.

The status updates in the database add them: see database/notification_queries.py.
"""

from database import notification_queries as queries


def list_notifications(limit):
    """Return {"unread": count, "items": newest first}."""
    return {
        "unread": queries.count_unread(),
        "items": queries.get_recent(limit),
    }


def mark_read(up_to_id):
    queries.mark_read(up_to_id)
