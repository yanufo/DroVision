"""Filter panels. Each returns query parameters for the list endpoint."""

import streamlit as st

from frontend.api_client import ApiError
from frontend.components.upload_check import upload_limits

# The API's report statuses (docs/api.md), in the order they are offered.
STATUS_OPTIONS = ["Queued", "Processing", "Failed", "Completed"]

ROW_SORT = {
    "Newest First": "created",
    "Report Name": "report_name",
    "Filename": "filename",
    "Drone Model": "drone_model",
    "UAV ID": "uav_id",
    "Inspection Date Time": "inspection_datetime",
    "Safe Clearance Distance (m)": "safe_clearance_distance",
    "Status": "status",
}

SOLAR_SORT = {
    "Newest First": "created",
    "Report Name": "report_name",
    "Inspection Site": "inspection_site",
    "Drone Model": "drone_model",
    "UAV ID": "uav_id",
    "Inspection Date Time": "inspection_datetime",
    "Status": "status",
}

def full_clearance():
    """(lowest, highest) safe clearance distance, from the server, or None."""
    try:
        return tuple(upload_limits()["safe_clearance_range"])
    except ApiError:
        return None


def unique_values(reports, field):
    return sorted({report[field] for report in reports})


def reset_filters(defaults):
    for key, value in defaults.items():
        st.session_state[key] = value


def add_dates(params, selected):
    # While the user has only picked the first date, there is one value.
    if len(selected) == 2:
        params["date_from"] = selected[0].isoformat()
        params["date_to"] = selected[1].isoformat()


def render_sorting(prefix, sort_options, defaults):
    """Return the sort parameters."""

    c1, c2, c3 = st.columns(3)

    sort = c1.selectbox(
        "Sort by",
        options=[""] + list(sort_options),
        key=f"{prefix}_sort_by",
    )
    order = c2.radio(
        "Order",
        options=["", "Descending", "Ascending"],
        horizontal=True,
        key=f"{prefix}_sort_order",
    )
    c3.button(
        "Reset",
        key=f"{prefix}_reset",
        use_container_width=True,
        on_click=reset_filters,
        args=({
            **defaults,
            f"{prefix}_sort_by": "",
            f"{prefix}_sort_order": "",
        },),
    )

    # "Newest First" always means that, whatever the order says.
    if sort in ("", "Newest First"):
        return {}

    return {
        "sort": sort_options[sort],
        "order": "asc" if order == "Ascending" else "desc",
    }


def render_row_filter(all_reports):

    with st.expander("Filters & Sort", expanded=True):

        search = st.text_input("Search report name or filename", key="row_search")

        f1, f2, f3, f4, f5 = st.columns(5)

        drone_models = f1.multiselect(
            "Drone Model",
            options=unique_values(all_reports, "drone_model"),
            key="row_drone",
        )
        uav_ids = f2.multiselect(
            "UAV ID",
            options=unique_values(all_reports, "uav_id"),
            key="row_uav",
        )
        statuses = f3.multiselect("Status", options=STATUS_OPTIONS, key="row_status")
        dates = f4.date_input("Inspection Date range", value=(), key="row_dates")

        full = full_clearance()
        clearance = full
        if full is not None:
            clearance = f5.slider(
                "Safe Clearance Distance (m)",
                min_value=full[0],
                max_value=full[1],
                value=full,
                key="row_clearance",
            )

        defaults = {
            "row_search": "",
            "row_drone": [],
            "row_uav": [],
            "row_status": [],
            "row_dates": (),
        }
        if full is not None:
            defaults["row_clearance"] = full
        params = render_sorting("row", ROW_SORT, defaults)

    params.update(
        search=search.strip(),
        drone_model=drone_models,
        uav_id=uav_ids,
        status=statuses,
    )
    add_dates(params, dates)

    if clearance != full:
        params["clearance_min"], params["clearance_max"] = clearance

    return params


def render_solar_filter(all_reports):

    with st.expander("Filters & Sort", expanded=True):

        search = st.text_input(
            "Search report name or inspection site",
            key="solar_search",
        )

        f1, f2, f3, f4 = st.columns(4)

        drone_models = f1.multiselect(
            "Drone Model",
            options=unique_values(all_reports, "drone_model"),
            key="solar_drone",
        )
        uav_ids = f2.multiselect(
            "UAV ID",
            options=unique_values(all_reports, "uav_id"),
            key="solar_uav",
        )
        statuses = f3.multiselect(
            "Status",
            options=["Uploading"] + STATUS_OPTIONS,
            key="solar_status",
        )
        dates = f4.date_input("Inspection Date range", value=(), key="solar_dates")

        params = render_sorting("solar", SOLAR_SORT, {
            "solar_search": "",
            "solar_drone": [],
            "solar_uav": [],
            "solar_status": [],
            "solar_dates": (),
        })

    params.update(
        search=search.strip(),
        drone_model=drone_models,
        uav_id=uav_ids,
        status=statuses,
    )
    add_dates(params, dates)

    return params
