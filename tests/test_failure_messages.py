"""The message users see when a pipeline run fails."""

import pytest

from backend import config, failure_messages


class FakeAirflow:
    def __init__(self, tasks):
        self.tasks = tasks

    def get_failed_tasks(self, dag_id, run_id):
        if isinstance(self.tasks, Exception):
            raise self.tasks
        return self.tasks


@pytest.fixture(autouse=True)
def messages(monkeypatch):
    monkeypatch.setattr(config, "FAILURE_MESSAGES", {"Dag": {"read_srt": "Check the .srt file."}})
    monkeypatch.setattr(config, "DEFAULT_FAILURE_MESSAGE", 'Failed at "{step}".')


def explain(monkeypatch, tasks):
    monkeypatch.setattr(failure_messages, "airflow", FakeAirflow(tasks))
    return failure_messages.explain("Dag", "run-1")


def test_configured_task(monkeypatch):
    assert explain(monkeypatch, [{"task_id": "read_srt"}]) == "Check the .srt file."


def test_first_failure_is_the_cause(monkeypatch):
    tasks = [{"task_id": "read_srt"}, {"task_id": "other"}]
    assert explain(monkeypatch, tasks) == "Check the .srt file."


def test_unknown_task_names_the_step(monkeypatch):
    tasks = [{"task_id": "group.generate_report"}]
    assert explain(monkeypatch, tasks) == 'Failed at "Generate report".'


def test_messages_are_per_dag(monkeypatch):
    monkeypatch.setattr(failure_messages, "airflow", FakeAirflow([{"task_id": "read_srt"}]))
    assert failure_messages.explain("OtherDag", "run-1") == 'Failed at "Read srt".'


@pytest.mark.parametrize("tasks", [[], ConnectionError("down")])
def test_unknown_cause(monkeypatch, tasks):
    assert explain(monkeypatch, tasks) == failure_messages.UNKNOWN_CAUSE


def test_long_messages_fit_the_column(monkeypatch):
    monkeypatch.setattr(config, "FAILURE_MESSAGES", {"Dag": {"t": "x" * 600}})
    assert len(explain(monkeypatch, [{"task_id": "t"}])) == failure_messages.MAX_LENGTH
