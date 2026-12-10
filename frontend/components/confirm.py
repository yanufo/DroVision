"""The two steps of starting a report: Details, then Review.

Next moves from the form to a review of what is about to be processed; only
the review's start button starts it. Both steps live in the same dialog:
Streamlit cannot open a dialog in a dialog.

The form is not left out on the review step, only hidden with CSS. Streamlit
forgets a widget's value on a run that does not draw it, and chosen files
cannot be put back into a picker, so Back would otherwise find an empty
form. The CSS targets the form's keyed container (.st-key-<key>), as
UPLOADER_CSS in solar_upload.py does; if a Streamlit upgrade changes that
class, the form shows above the review instead, and nothing breaks.
"""

import streamlit as st


def md(text):
    """Text the user typed or chose, safe inside Markdown and a table."""
    return "".join(f"\\{c}" if c in "\\`*_[]<>|#" else c for c in str(text or "-"))


def when(value):
    """A date/time for a summary, e.g. "26 Nov 2026 12:00"."""
    return value.strftime("%d %b %Y %H:%M") if value else "not set"


def reviewing(key):
    """True on the review step."""
    return bool(st.session_state.get(f"{key}_reviewing"))


def go_to_review(key):
    """Next's on_click."""
    st.session_state[f"{key}_reviewing"] = True


def back_to_form(key):
    """Back's on_click; also for going back after an error."""
    st.session_state[f"{key}_reviewing"] = False


def review(key, ready, form_key, summary, start_label):
    """The review step. Call it after the form is drawn. True on start.

    key: unique per form; its Next button calls go_to_review(key). ready:
    whether the form may be sent, checked on every run of the review; if
    not, the form comes back and the caller shows why. form_key: the key of
    the container holding the form, hidden while reviewing. summary: a
    function that draws the summary. start_label: the start button's text.
    """

    if reviewing(key) and not ready:
        back_to_form(key)

    if not reviewing(key):
        return False

    st.markdown(
        f"<style>.st-key-{form_key} {{ display: none; }}</style>",
        unsafe_allow_html=True,
    )

    # In a placeholder, so it can go once the start button is clicked:
    # during the upload its buttons would only interrupt it.
    slot = st.empty()
    with slot.container():
        st.markdown("### Please check before processing")
        summary()
        st.divider()

        back, go = st.columns(2)
        back.button(
            "Back",
            key=f"{key}_back",
            use_container_width=True,
            on_click=back_to_form,
            args=(key,),
        )
        started = go.button(
            start_label,
            key=f"{key}_start",
            use_container_width=True,
            type="primary",
        )

    if started:
        slot.empty()
    return started


def failed_to_start(key, message):
    """Show why sending failed, with a way back to the form."""
    back_to_form(key)
    st.error(message)
    st.button("Back to the form", key=f"{key}_after_error")
