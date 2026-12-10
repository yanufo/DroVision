"""What the new-report forms ask the server before sending anything.

The forms decide nothing themselves: the server says which files a picker
offers (upload_limits) and what is wrong with the form (check_*). This module
only caches the answers, so a Streamlit rerun does not ask again.
"""

import json

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError


@st.cache_data(ttl=300, show_spinner=False)
def upload_limits():
    """See api_client.get_upload_limits(). Raises ApiError; errors are not cached."""
    return api_client.get_upload_limits()


def form_settings():
    """upload_limits() for a form. Without them the form cannot be set up,
    so it is replaced by an error message (st.stop)."""
    try:
        return upload_limits()
    except ApiError as error:
        st.error(f"The form cannot be shown: {error}")
        st.stop()


def picker_types(file_types):
    """Streamlit file_uploader types, e.g. ["jpg", "xml"], from [".jpg", ".xml"]."""
    return sorted({t.lstrip(".").lower() for t in file_types})


def types_text(file_types):
    """".JPG, .JPEG" for a caption."""
    return ", ".join(t.upper() for t in file_types)


@st.cache_data(ttl=60, show_spinner=False)
def _check(inspection_type, body):
    """body is JSON text, so that the cache can tell requests apart."""
    request = json.loads(body)
    if inspection_type == "solar":
        return api_client.check_solar_report(**request)
    return api_client.check_row_report(**request)


def check_solar(details, files, report_id=None, locations=None):
    """{"problems", "warnings"} of a Solar form, as the server sees them.

    Raises ApiError.
    """
    return _check("solar", json.dumps(
        {
            "details": details,
            "files": files,
            "report_id": report_id,
            "locations": locations,
        },
        sort_keys=True,
    ))


def check_row(details, video, srt):
    """Problems of a Right-of-Way form, as the server sees them. Raises ApiError."""
    return _check("row", json.dumps(
        {"details": details, "video": video, "srt": srt},
        sort_keys=True,
    ))


def problems_for(problems, field):
    return [p["detail"] for p in problems if p["field"] == field]


def show_problems(problems):
    """All problems in one error box."""
    if len(problems) == 1:
        st.error(problems[0]["detail"])
    elif problems:
        st.error("\n".join(f"- {p['detail']}" for p in problems))


def show_warnings(warnings, key):
    """Warnings in one box, and a box to tick to go ahead anyway.

    Returns True if there are none or the box is ticked.
    """
    if not warnings:
        return True
    st.warning(
        "\n".join(f"- {w['detail']}" for w in warnings)
        if len(warnings) > 1 else warnings[0]["detail"],
        icon="⚠️",
    )
    return st.checkbox("Continue anyway", key=key)


def check_failed(error: ApiError):
    st.error(f"The form could not be checked: {error}")
