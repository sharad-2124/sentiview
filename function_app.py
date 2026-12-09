"""Azure Functions entry point (Python v2 programming model).

POST /jobs?url=...   start (or join) an analysis      -> {"job_id"}
GET  /jobs/{id}      poll progress / fetch the result
GET  /health
queue 'sentiview-jobs'  -> worker that does the analysis
timer (daily)           -> deletes data older than 30 days
"""
import json
import logging
import os

import azure.functions as func

from backend.handlers import get_deps, job_status, process_job, start_job
from backend.store import AzureStore

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
log = logging.getLogger("sentiview")

_store = None


def store():
    global _store
    if _store is None:
        _store = AzureStore(os.environ["AzureWebJobsStorage"])
    return _store


def _json(status, body):
    return func.HttpResponse(json.dumps(body), status_code=status, mimetype="application/json")


@app.route(route="health", methods=["GET"])
def health(req: func.HttpRequest) -> func.HttpResponse:
    return _json(200, {"ok": True})


@app.route(route="jobs", methods=["POST"])
@app.queue_output(arg_name="outq", queue_name="sentiview-jobs", connection="AzureWebJobsStorage")
def create_job(req: func.HttpRequest, outq: func.Out[str]) -> func.HttpResponse:
    url = req.params.get("url")
    if not url:
        return _json(400, {"detail": "Missing url"})
    client = req.headers.get("X-Sentiview-Client", "")[:64]
    status, body, enqueue = start_job(
        store(), client, url,
        hourly=int(os.getenv("CLIENT_HOURLY_LIMIT", "10")),
        daily=int(os.getenv("GLOBAL_DAILY_LIMIT", "500")),
    )
    if enqueue:
        outq.set(enqueue)
    return _json(status, body)


@app.route(route="jobs/{job_id}", methods=["GET"])
def get_job(req: func.HttpRequest) -> func.HttpResponse:
    status, body = job_status(store(), req.route_params["job_id"])
    return _json(status, body)


@app.queue_trigger(arg_name="msg", queue_name="sentiview-jobs", connection="AzureWebJobsStorage")
def worker(msg: func.QueueMessage) -> None:
    process_job(store(), get_deps(), msg.get_body().decode("utf-8"))


@app.timer_trigger(schedule="0 0 3 * * *", arg_name="timer", run_on_startup=False)
def purge_old(timer: func.TimerRequest) -> None:
    n = store().purge(older_than_days=30)
    log.info("[purge] deleted %d records older than 30 days", n)
