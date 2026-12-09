"""The bell in the sidebar: reports that have Completed or Failed.

Read or unread is shared by everyone, because there are no user accounts.
"""

from datetime import datetime, timezone

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.status import status_badge_html

LIMIT = 20

# Toasts shown at once; more would cover the page.
MAX_TOASTS = 3

PAGES = {
    "row": ("pages/Row_report.py", "Right-of-Way"),
    "solar": ("pages/Solar_report.py", "Solar Panel"),
}

SEEN_KEY = "notifications_seen_id"

# (inspection_type, report_id) of the report a notification asked to open.
# The report page opens its preview and removes the key.
OPEN_REPORT_KEY = "open_report"


def time_ago(created_at):
    """created_at is UTC without a timezone, as the API returns it."""
    created = datetime.fromisoformat(created_at).replace(tzinfo=timezone.utc)
    minutes = int((datetime.now(timezone.utc) - created).total_seconds() // 60)

    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 24 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // (24 * 60)} d ago"


def toast_new(items):
    """Toast notifications that arrived since the last check in this session.

    The first check only remembers the newest ID, so opening the app does not
    toast old notifications.
    """
    newest = max((item["id"] for item in items), default=0)
    seen = st.session_state.get(SEEN_KEY)
    st.session_state[SEEN_KEY] = max(newest, seen or 0)

    if seen is None:
        return

    new = [item for item in items if item["id"] > seen]

    for item in reversed(new[:MAX_TOASTS]):
        if item["status"] == "Failed":
            st.toast(f"Report **{item['report_name']}** failed.", icon="❌")
        else:
            st.toast(f"Report **{item['report_name']}** is ready.", icon="✅")


def show_item(item):
    page, type_name = PAGES[item["inspection_type"]]

    with st.container(border=True):
        marker = "" if item["is_read"] else "🔵 "
        st.markdown(
            f"{marker}{status_badge_html(item['status'])} "
            f"<small>{type_name} · {time_ago(item['created_at'])}</small>",
            unsafe_allow_html=True,
        )
        # text(), because the name was typed by a user and is not Markdown
        st.text(item["report_name"])

        if item["message"]:
            st.caption(item["message"])

        label = "View error" if item["status"] == "Failed" else "Open report"
        if st.button(
            label,
            icon="➡️",
            key=f"notif_open_{item['id']}",
            use_container_width=True,
        ):
            st.session_state[OPEN_REPORT_KEY] = (
                item["inspection_type"],
                item["report_id"],
            )
            st.switch_page(page)


@st.fragment(run_every=10)
def notification_bell():
    """Call inside `with st.sidebar:`. Checks for new notifications every 10 seconds."""

    try:
        data = api_client.get_notifications(LIMIT)
    except ApiError:
        # The server is unreachable; the pages say so. Try again later.
        return

    items, unread = data["items"], data["unread"]
    toast_new(items)

    label = f"🔔 Notifications ({unread})" if unread else "🔔 Notifications"

    with st.popover(label, use_container_width=True):
        if not items:
            st.caption("No notifications yet. Finished and failed reports appear here.")
            return

        if unread and st.button("Mark all as read", use_container_width=True):
            try:
                api_client.mark_notifications_read(items[0]["id"])
            except ApiError as error:
                st.error(str(error))
                return
            st.rerun(scope="fragment")

        for item in items:
            show_item(item)
