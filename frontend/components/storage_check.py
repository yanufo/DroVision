"""Warns before a new report is started if the disk may fill up."""

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError

GB = 1024**3

HELP = (
    "The uploaded files are copied to this computer, and processing creates "
    "many more files while it runs. Deleting old reports frees space. On a "
    "Windows laptop (WSL), Windows only gets the space back after WSL's "
    "virtual disk is compacted."
)


def format_size(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


@st.cache_data(ttl=10, show_spinner=False)
def _estimate(inspection_type, sizes):
    return api_client.get_storage_estimate(inspection_type, **dict(sizes))


def storage_notice(inspection_type, sizes, key):
    """Show the space a new report needs. Return True if it may be started.

    sizes are upload sizes in bytes, as get_storage_estimate expects them.
    When space is short the user must tick "Continue anyway".
    """

    if not any(sizes.values()):
        return True

    try:
        estimate = _estimate(inspection_type, tuple(sorted(sizes.items())))
    except ApiError:
        st.info("Free disk space could not be checked.")
        return True

    needed = format_size(estimate["required"])
    free = format_size(estimate["free"])

    if estimate["sufficient"]:
        st.caption(f"💾 Needs about {needed} · {free} free", help=HELP)
        return True

    st.warning(
        f"**Low disk space.** This report may need about {needed} (uploaded "
        f"files plus processing files), but only {free} is free. Processing "
        "may fail. Free up space or delete old reports first.",
        icon="⚠️",
    )

    return st.checkbox("Continue anyway", key=key, help=HELP)


def storage_text(inspection_type, sizes):
    """"about 12.0 GB needed · 80.0 GB free" for a summary, or None."""
    if not any(sizes.values()):
        return None
    try:
        estimate = _estimate(inspection_type, tuple(sorted(sizes.items())))
    except ApiError:
        return None
    return (
        f"about {format_size(estimate['required'])} needed · "
        f"{format_size(estimate['free'])} free"
    )


def check_storage_again(inspection_type, sizes):
    """Refresh the estimate before starting, so it is not up to 10 s old."""
    _estimate.clear()
    try:
        return _estimate(inspection_type, tuple(sorted(sizes.items())))["sufficient"]
    except ApiError:
        return True
