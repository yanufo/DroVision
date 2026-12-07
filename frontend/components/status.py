"""Status badges, shared by the report tables."""

import streamlit as st

from frontend.api_client import ApiError

STATUS_COLORS = {
    "Uploading": "#8E24AA",
    "Queued": "#1E88E5",
    "Processing": "#FB8C00",
    "Completed": "#43A047",
    "Failed": "#E53935",
}


def status_badge_html(status):

    color = STATUS_COLORS.get(
        status,
        "#757575",
    )

    return (
        f'<span style="'
        f'background-color:{color}; '
        f'color:white; '
        f'padding:3px 12px; '
        f'border-radius:12px; '
        f'font-size:0.85em; '
        f'font-weight:600; '
        f'white-space:nowrap;">'
        f'{status}'
        f'</span>'
    )


@st.fragment(run_every=5)
def refresh_statuses(get_statuses, status_placeholders):
    """get_statuses is the api_client function for the inspection type."""

    try:
        status_map = get_statuses(list(status_placeholders))
    except ApiError:
        # Keep the last known badges and try again in 5 seconds.
        return

    for rid, placeholder in status_placeholders.items():

        status = status_map.get(rid)

        if status is not None:
            placeholder.markdown(
                status_badge_html(status),
                unsafe_allow_html=True,
            )
