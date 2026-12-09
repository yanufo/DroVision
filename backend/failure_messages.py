"""Turns a failed Airflow run into a message users can act on.

The message depends on which task of the run failed, as configured in
failure_messages in config/config.yml. Unknown tasks get the default message,
which names the step.
"""

import logging

from backend import airflow, config

logger = logging.getLogger(__name__)

# The size of inspection_reports.error_message
MAX_LENGTH = 500

# When the failed task cannot be found out.
UNKNOWN_CAUSE = (
    "Processing failed. Try again. If it fails again, contact the administrator."
)


def step_name(task_id):
    """generate_report or tg.generate-report -> "Generate report"."""
    words = task_id.rsplit(".", 1)[-1].replace("_", " ").replace("-", " ").split()
    return " ".join(words).capitalize() or task_id


def message_for_task(dag_id, task_id):
    message = config.FAILURE_MESSAGES.get(dag_id, {}).get(task_id)
    if message is None:
        message = config.DEFAULT_FAILURE_MESSAGE.replace("{step}", step_name(task_id))
    return message


def explain(dag_id, run_id):
    """The message for a failed run. Never raises."""
    try:
        failed = airflow.get_failed_tasks(dag_id, run_id) if run_id else []
    except Exception as error:
        logger.warning("Could not read the failed tasks of %s %s: %s", dag_id, run_id, error)
        failed = []

    if failed:
        message = message_for_task(dag_id, failed[0]["task_id"])
    else:
        message = UNKNOWN_CAUSE

    return message[:MAX_LENGTH]
