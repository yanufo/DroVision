"""Fill in the Inspection Date Time from the uploaded files.

The forms read when the files were taken (gps.py) and put that in the field,
unless the user has typed their own time. The field is a keyed
st.datetime_input that takes its value from session state only.
"""

import streamlit as st


def prefill_datetime(key, detected, initial=None, state=None):
    """Put `detected` in the datetime field `key`, unless the user changed it.

    Call before the widget is drawn. `initial` is the field's first value
    (a retried report's stored time); it is replaced like a filled-in value.
    The field is filled when `detected` changes and the field is empty or
    still holds the last filled-in value. Seconds are dropped: the field
    has minute steps.

    Returns True if the field shows the detected time.
    """
    state = st.session_state if state is None else state
    auto_key, seen_key = f"{key}_auto", f"{key}_detected"

    if key not in state:
        state[key] = initial
        state[auto_key] = initial

    if detected is not None:
        detected = detected.replace(second=0, microsecond=0)

    if detected != state.get(seen_key):
        state[seen_key] = detected
        if detected is not None and state[key] in (None, state.get(auto_key)):
            state[key] = detected
            state[auto_key] = detected

    return detected is not None and state[key] == detected
