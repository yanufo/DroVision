#!/usr/bin/env python3
"""A stand-in for Airflow and both Solar DAGs, for development without them.

    python3 scripts/mock_airflow.py --solar-dir /data/solar --port 8082

It answers the Airflow requests that the backend makes and writes a small HTML
report. Nothing is really processed. Put one of these in the report name to see
a failure. Trying again then succeeds:

    failfirst    the preprocessing DAG fails
    failsecond   the processing DAG fails
"""

import argparse
import json
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

FIRST_DAG = "SolarPreprocessingPipeline"
SECOND_DAG = "MockSolarProcessing"

# The task each DAG reports as failed. Add a message for one of them under
# failure_messages in config/config.yml to see it; the other shows the default.
FAILING_TASKS = {FIRST_DAG: "read_images", SECOND_DAG: "generate_report"}

runs = {}  # dag_run_id -> {"name", "created", "fails"}


def describe(run_id, dag_id, name, start, end, result):
    now = datetime.now(timezone.utc)
    state = "queued" if now < start else "running" if now < end else result
    return {
        "dag_id": dag_id,
        "dag_run_id": run_id,
        "conf": {"report_name": name},
        "state": state,
        "start_date": start.isoformat() if now >= start else None,
        "end_date": end.isoformat() if now >= end else None,
    }


def first_run(run_id):
    run = runs[run_id]
    start = run["created"] + args.step
    result = "failed" if run["fails"] == "failfirst" else "success"
    return describe(run_id, FIRST_DAG, run["name"], start, start + args.step, result)


def second_run(run_id):
    """Exists once the first run has succeeded."""
    if first_run(run_id)["state"] != "success":
        return None

    run = runs[run_id]
    start = run["created"] + 2 * args.step
    result = "failed" if run["fails"] == "failsecond" else "success"
    second = describe(
        f"triggered-{run_id}", SECOND_DAG, run["name"], start, start + args.step, result
    )

    if second["state"] == "success" and not run["written"]:
        run["written"] = True
        write_report(run["name"])

    return second


def task_instances(dag_id, run_id, second):
    """One task per DAG, failed if the run failed: FAILING_TASKS names it."""
    run = (
        first_run(run_id) if dag_id == FIRST_DAG and run_id in runs
        else next((r for r in second if r["dag_run_id"] == run_id), None)
    )
    if run is None:
        return {"task_instances": [], "total_entries": 0}
    task = {
        "task_id": FAILING_TASKS[dag_id],
        "state": run["state"],
        "end_date": run["end_date"],
    }
    return {"task_instances": [task], "total_entries": 1}


def write_report(name):
    folder = args.solar_dir / name
    metadata = json.loads((folder / "report_metadata.json").read_text(encoding="utf-8"))
    outputs = folder / "Output"
    outputs.mkdir(exist_ok=True)
    (outputs / "Report.html").write_text(
        "<html><head></head><body><h1>Mock solar report</h1><pre>"
        + json.dumps(metadata, indent=2)
        + "</pre></body></html>",
        encoding="utf-8",
    )


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def parts(self):
        # /api/v1/dags/<dag>/dagRuns[/<run>]
        return urlsplit(self.path).path.strip("/").split("/")[3:]

    def body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))

    def do_POST(self):
        body = self.body()
        if self.parts() != [FIRST_DAG, "dagRuns"]:
            return self.reply(404, {"title": "DAG not found"})

        run_id, name = body["dag_run_id"], body["conf"]["report_name"]
        if run_id in runs:
            return self.reply(409, {"title": "Conflict"})

        is_retry = any(run["name"] == name for run in runs.values())
        fails = next((f for f in ("failfirst", "failsecond") if f in name), None)
        runs[run_id] = {
            "name": name,
            "created": datetime.now(timezone.utc),
            "fails": None if is_retry else fails,
            "written": False,
        }
        self.reply(200, first_run(run_id))

    def do_GET(self):
        # Writes reports that are due, whichever request arrives.
        second = [run for run in map(second_run, reversed(list(runs))) if run]

        match self.parts():
            case [dag, "dagRuns"] if dag == SECOND_DAG:
                self.reply(200, {"dag_runs": second, "total_entries": len(second)})
            case [dag, "dagRuns", run_id] if dag == FIRST_DAG and run_id in runs:
                self.reply(200, first_run(run_id))
            case [dag, "dagRuns", run_id, "taskInstances"]:
                self.reply(200, task_instances(dag, run_id, second))
            case _:
                self.reply(404, {"title": "Not found"})

    def do_PATCH(self):
        self.body()
        self.reply(200, {"state": "failed"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--solar-dir", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8082)
    parser.add_argument("--step", type=lambda s: timedelta(seconds=float(s)),
                        default=timedelta(seconds=10), help="seconds per stage")
    args = parser.parse_args()

    print(f"Mock Airflow on port {args.port}. Set SOLAR_PROCESSING_DAG_ID={SECOND_DAG}")
    ThreadingHTTPServer(("0.0.0.0", args.port), Handler).serve_forever()
