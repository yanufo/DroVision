import pandas as pd
import streamlit as st

STATUS_OPTIONS = ['Queued','Processing','Failed','Completed']
SORT_OPTIONS = ["Newest First","Filename","UAV ID","Inspection Date Time","Safe Clearance Distance (m)","Status",]


def reset_filters():
    st.session_state["uav_filter"] = []
    st.session_state["status_filter"] = []
    st.session_state["date_range"] = ()
    st.session_state["safe_range"] = (0, 200)
    st.session_state["sort_by"] = ""
    st.session_state["sort_order"] = ""


def render_filter(uav_ids):

    with st.expander(
        "Filters & Sort",
        expanded=True,
    ):

        f1, f2, f3, f4 = st.columns(4)

        # -----------------------------------------
        # UAV
        # -----------------------------------------
        uav_selected = f1.multiselect(
            "UAV ID",
            options=uav_ids,
            key="uav_filter",
        )

        # -----------------------------------------
        # Status
        # -----------------------------------------
        status_selected = f2.multiselect(
            "Status",
            options=STATUS_OPTIONS,
            key="status_filter",
        )

        # -----------------------------------------
        # Date
        # -----------------------------------------
        date_selected = f3.date_input(
            "Inspection Date range",
            value=(),
            key="date_range",
        )

        # -----------------------------------------
        # Safe clearance
        # -----------------------------------------
        clearance_distance_selected = f4.slider(
            "Safe Clearance Distance (m)",
            min_value=0,
            max_value=200,
            value=(0, 200),
            key="safe_range",
        )

        f7, f8, f9 = st.columns(3)

        # -----------------------------------------
        # Sorting
        # -----------------------------------------
        sorting_criteria = f7.selectbox(
            "Sort by",
            options=[""] + SORT_OPTIONS,
            key="sort_by",
        )

        # -----------------------------------------
        # Order
        # -----------------------------------------
        order_selected = f8.radio(
            "Order",
            options=["", "Descending", "Ascending"],
            horizontal=True,
            key="sort_order",
        )

        # -----------------------------------------
        # Reset
        # -----------------------------------------
        f9.button(
            "Reset",
            key="report_reset_button",
            type="secondary",
            use_container_width=True,
            on_click=reset_filters,
        )

    # -----------------------------------------
    # No clearance filter if full range
    # -----------------------------------------
    if clearance_distance_selected == (0, 200):
        clearance_distance_selected = None

    return (
        uav_selected,
        status_selected,
        date_selected,
        clearance_distance_selected,
        sorting_criteria,
        order_selected,
    )


def filter_reports(
    df,
    uavids_selection,
    status_selection,
    date_selection,
    clearance_selection,
    sorting_selection,
    order_selection,
):
    # -----------------------------------------
    # Reset
    # -----------------------------------------
    # if reset_selection:
    #     return df.copy()

    filtered_df = df.copy()

    # -----------------------------------------
    # UAV ID filter
    # -----------------------------------------
    if uavids_selection:
        filtered_df = filtered_df[
            filtered_df["uav_id"].isin(uavids_selection)
        ]

    # -----------------------------------------
    # Status filter
    # -----------------------------------------
    if status_selection:
        filtered_df = filtered_df[
            filtered_df["status"].isin(status_selection)
        ]

    # -----------------------------------------
    # Inspection Date filter
    # -----------------------------------------
    if (
        date_selection
        and isinstance(date_selection, (tuple, list))
        and len(date_selection) == 2
    ):
        date_start, date_end = date_selection

        inspection_dates = pd.to_datetime(
            filtered_df["inspection_datetime"]
        ).dt.date

        filtered_df = filtered_df[
            (inspection_dates >= date_start)
            & (inspection_dates <= date_end)
        ]

    # -----------------------------------------
    # Clearance Distance filter
    # -----------------------------------------
    if (
        clearance_selection
        and isinstance(clearance_selection, (tuple, list))
        and len(clearance_selection) == 2
    ):
        clearance_min, clearance_max = clearance_selection

        filtered_df = filtered_df[
            (
                filtered_df["safe_clearance_distance"]
                >= clearance_min
            )
            & (
                filtered_df["safe_clearance_distance"]
                <= clearance_max
            )
        ]

    # -----------------------------------------
    # Sorting
    # -----------------------------------------
    SORT_COLUMNS = {
        "Inspection Date Time": "inspection_datetime",
        "Filename": "filename",
        "Clearance Distance": "safe_clearance_distance",
        "UAV ID": "uav_id",
        "Status": "status",
    }

    if sorting_selection in SORT_COLUMNS:

        sort_column = SORT_COLUMNS[sorting_selection]

        ascending = (
            order_selection == "Ascending"
        )

        filtered_df = filtered_df.sort_values(
            by=sort_column,
            ascending=ascending,
        )
    else:
        filtered_df = filtered_df.sort_index(ascending=False)

    return filtered_df
