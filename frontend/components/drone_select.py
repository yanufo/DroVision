"""The Drone Model dropdown of the new-report forms."""

import streamlit as st

from frontend import api_client


@st.cache_data(ttl=300, show_spinner=False)
def allowed_drone_models(inspection_type):
    """Raises ApiError. Errors are not cached."""
    return api_client.get_drone_models(inspection_type)


def drone_model_select(inspection_type, key, default=None):
    """A selectbox with the drone models allowed for the inspection type.

    Nothing is preselected, so the user chooses on purpose; default (a
    retried report's model) is preselected if it is allowed. Returns the
    chosen name, or None if none is chosen or the list cannot be loaded.
    """
    try:
        options = allowed_drone_models(inspection_type)
    except api_client.ApiError as error:
        st.error(f"Could not load the drone models: {error}")
        return None

    index = options.index(default) if default in options else None
    return st.selectbox(
        "Drone Model",
        options=options,
        index=index,
        placeholder="Choose a drone model",
        key=key,
    )
