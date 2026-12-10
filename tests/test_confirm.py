"""The Details and Review steps of starting a report (frontend/components/confirm.py)."""

from streamlit.testing.v1 import AppTest


def form():
    import streamlit as st

    from frontend.components.confirm import go_to_review, review, reviewing

    with st.container(key="the_form"):
        name = st.text_input("Report Name")

    ready = reviewing("t") and bool(name)
    if reviewing("t") and not name:
        st.error("Please enter a report name.")

    started = review(
        "t", ready, "the_form", lambda: st.markdown(f"Summary of {name}"),
        "Start Processing",
    )
    if started:
        st.session_state.sent = st.session_state.get("sent", 0) + 1
    elif not reviewing("t"):
        st.button("Next", on_click=go_to_review, args=("t",))


def text(app):
    return " ".join(m.value for m in app.markdown)


def labels(app):
    return [b.label for b in app.button]


def button(app, label):
    return next(b for b in app.button if b.label == label)


def form_hidden(app):
    return ".st-key-the_form { display: none; }" in text(app)


def test_next_shows_only_the_review():
    app = AppTest.from_function(form).run()
    assert labels(app) == ["Next"]
    app.text_input[0].input("r1").run()

    button(app, "Next").click().run()

    assert "Summary of r1" in text(app)
    assert form_hidden(app)
    assert labels(app) == ["Back", "Start Processing"]
    assert "sent" not in app.session_state


def test_back_keeps_what_was_typed():
    app = AppTest.from_function(form).run()
    app.text_input[0].input("r1").run()
    button(app, "Next").click().run()

    button(app, "Back").click().run()

    assert not form_hidden(app)
    assert "Summary of" not in text(app)
    assert app.text_input[0].value == "r1"
    assert labels(app) == ["Next"]


def test_start_sends_once_and_clears_the_review():
    app = AppTest.from_function(form).run()
    app.text_input[0].input("r1").run()
    button(app, "Next").click().run()

    button(app, "Start Processing").click().run()

    assert app.session_state.sent == 1
    assert "Summary of" not in text(app)
    assert "Start Processing" not in labels(app)


def test_next_with_a_problem_stays_on_the_form():
    app = AppTest.from_function(form).run()

    button(app, "Next").click().run()

    assert not form_hidden(app)
    assert app.error[0].value == "Please enter a report name."
    assert labels(app) == ["Next"]
