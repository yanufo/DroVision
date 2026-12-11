"""Filling in the Inspection Date Time from the uploaded files."""

from datetime import datetime

from frontend.components.prefill import prefill_datetime

KEY = "dt"
TAKEN = datetime(2026, 10, 8, 14, 5, 18)
LATER = datetime(2026, 10, 8, 15, 30, 2)


def test_empty_until_files_are_chosen():
    state = {}
    assert not prefill_datetime(KEY, None, state=state)
    assert state[KEY] is None


def test_fills_in_to_the_minute():
    state = {}
    assert prefill_datetime(KEY, TAKEN, state=state)
    assert state[KEY] == datetime(2026, 10, 8, 14, 5)


def test_follows_new_files_while_untouched():
    state = {}
    prefill_datetime(KEY, TAKEN, state=state)
    assert prefill_datetime(KEY, LATER, state=state)
    assert state[KEY] == datetime(2026, 10, 8, 15, 30)


def test_keeps_a_time_the_user_typed():
    state = {}
    prefill_datetime(KEY, TAKEN, state=state)
    typed = datetime(2026, 10, 9, 9, 0)
    state[KEY] = typed

    assert not prefill_datetime(KEY, TAKEN, state=state)
    assert not prefill_datetime(KEY, LATER, state=state)
    assert state[KEY] == typed


def test_a_cleared_field_is_not_refilled_on_every_run():
    state = {}
    prefill_datetime(KEY, TAKEN, state=state)
    state[KEY] = None

    prefill_datetime(KEY, TAKEN, state=state)
    assert state[KEY] is None

    # Other files: filled in again.
    prefill_datetime(KEY, LATER, state=state)
    assert state[KEY] == datetime(2026, 10, 8, 15, 30)


def test_a_retry_shows_its_stored_time_until_new_files_come():
    stored = datetime(2026, 9, 1, 8, 0)
    state = {}
    assert not prefill_datetime(KEY, None, initial=stored, state=state)
    assert state[KEY] == stored

    assert prefill_datetime(KEY, TAKEN, initial=stored, state=state)
    assert state[KEY] == datetime(2026, 10, 8, 14, 5)
