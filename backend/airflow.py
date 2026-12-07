import requests

from backend import config


def stop_airflow_run(dag_id, dag_run_id):

    url = (
        f"{config.AIRFLOW_URL.rstrip('/')}/api/v1/"
        f"dags/{dag_id}/dagRuns/{dag_run_id}"
    )

    return requests.patch(
        url,
        auth=(config.AIRFLOW_API_USER, config.AIRFLOW_API_PASSWORD),
        json={"state": "failed"},
    )
