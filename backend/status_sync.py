"""Keeps report statuses in step with Airflow, in a thread of the API process.

Every STATUS_SYNC_SECONDS it runs one round of each inspection type's sync:
backend/solar_status_sync.py and backend/row_status_sync.py. A failure in one
round is logged and retried in the next; it never stops the thread.
"""

import logging
import threading
import time

from backend import config, row_status_sync, solar_status_sync

logger = logging.getLogger(__name__)

SYNCS = {
    "Solar": solar_status_sync.sync_once,
    "Right-of-Way": row_status_sync.sync_once,
}


def _run_forever():
    while True:
        for name, sync_once in SYNCS.items():
            try:
                sync_once()
            except Exception as error:
                logger.warning("%s status check failed: %s", name, error)

        time.sleep(config.STATUS_SYNC_SECONDS)


def start():
    threading.Thread(target=_run_forever, name="status-sync", daemon=True).start()
