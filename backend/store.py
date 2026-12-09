"""State for the job API: jobs, result cache, 'running' pointers, rate limits.

Serverless instances are stateless and short-lived, so nothing may live in
process memory in production. AzureStore keeps it all in one Table Storage
table; MemoryStore has the same interface for local dev and tests.
"""
import json
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone


EMULATOR_CONNECTION = (
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "TableEndpoint=http://127.0.0.1:10002/devstoreaccount1;"
)


def _now():
    return time.time()


class _RateLimitMixin:
    def _incr(self, pk, rk):  # pragma: no cover - implemented by subclasses
        raise NotImplementedError

    def hit_rate_limit(self, client_id, hourly, daily):
        """Count one analysis. Returns None if allowed, else 'hourly' / 'daily'.
        A limit of 0 means unlimited."""
        t = time.gmtime()
        if hourly and self._incr("rl", f"c|{client_id}|{time.strftime('%Y%m%d%H', t)}") > hourly:
            return "hourly"
        if daily and self._incr("rl", f"g|{time.strftime('%Y%m%d', t)}") > daily:
            return "daily"
        return None


class MemoryStore(_RateLimitMixin):
    def __init__(self):
        self._lock = threading.RLock()
        self.jobs, self.cache, self.running, self.counters = {}, {}, {}, {}

    def get_cache(self, video_id, max_age_days):
        with self._lock:
            hit = self.cache.get(video_id)
            if hit and _now() - hit[1] < max_age_days * 86400:
                return hit[0]
        return None

    def set_cache(self, video_id, result):
        with self._lock:
            self.cache[video_id] = (result, _now())

    def create_job(self, video_id, url, status="running", result=None):
        jid = uuid.uuid4().hex
        with self._lock:
            self.jobs[jid] = {
                "status": status, "video_id": video_id, "url": url, "result": result,
                "error": None, "created": _now(),
                "progress": {"stage": "fetching" if status == "running" else "done", "done": 0, "total": 0},
            }
        return jid

    def get_job(self, job_id):
        with self._lock:
            j = self.jobs.get(job_id)
            return json.loads(json.dumps(j)) if j else None

    def update_job(self, job_id, **fields):
        with self._lock:
            if job_id in self.jobs:
                self.jobs[job_id].update(fields)

    def find_running(self, video_id, max_age_s=600):
        with self._lock:
            r = self.running.get(video_id)
            if r and _now() - r[1] < max_age_s:
                j = self.jobs.get(r[0])
                if j and j["status"] == "running":
                    return r[0]
        return None

    def set_running(self, video_id, job_id):
        with self._lock:
            self.running[video_id] = (job_id, _now())

    def clear_running(self, video_id, job_id):
        with self._lock:
            if self.running.get(video_id, (None,))[0] == job_id:
                self.running.pop(video_id, None)

    def _incr(self, pk, rk):
        with self._lock:
            self.counters[rk] = self.counters.get(rk, 0) + 1
            return self.counters[rk]

    def purge(self, older_than_days):
        cutoff = _now() - older_than_days * 86400
        with self._lock:
            n = 0
            for k in [k for k, v in self.cache.items() if v[1] < cutoff]:
                del self.cache[k]; n += 1
            for k in [k for k, v in self.jobs.items() if v["created"] < cutoff]:
                del self.jobs[k]; n += 1
        return n


class AzureStore(_RateLimitMixin):
    """Azure Table Storage backend (one table, partition key = record type)."""

    def __init__(self, connection_string, table_name="sentiview"):
        from azure.data.tables import TableServiceClient
        if connection_string.strip() == "UseDevelopmentStorage=true":   # local emulator (Azurite)
            connection_string = EMULATOR_CONNECTION
        svc = TableServiceClient.from_connection_string(connection_string)
        svc.create_table_if_not_exists(table_name)
        self.t = svc.get_table_client(table_name)

    # -- cache ---------------------------------------------------------
    def get_cache(self, video_id, max_age_days):
        from azure.core.exceptions import ResourceNotFoundError
        try:
            e = self.t.get_entity("cache", video_id)
        except ResourceNotFoundError:
            return None
        if _now() - float(e["cached_at"]) > max_age_days * 86400:
            return None
        return json.loads(e["result"])

    def set_cache(self, video_id, result):
        from azure.data.tables import UpdateMode
        self.t.upsert_entity({"PartitionKey": "cache", "RowKey": video_id,
                              "result": json.dumps(result), "cached_at": _now()},
                             mode=UpdateMode.REPLACE)

    # -- jobs ----------------------------------------------------------
    def create_job(self, video_id, url, status="running", result=None):
        jid = uuid.uuid4().hex
        self.t.create_entity({
            "PartitionKey": "job", "RowKey": jid, "status": status, "video_id": video_id,
            "url": url, "result": json.dumps(result) if result else "", "error": "",
            "created": _now(),
            "stage": "fetching" if status == "running" else "done", "done": 0, "total": 0,
        })
        return jid

    def get_job(self, job_id):
        from azure.core.exceptions import ResourceNotFoundError
        try:
            e = self.t.get_entity("job", job_id)
        except ResourceNotFoundError:
            return None
        return {
            "status": e["status"], "video_id": e["video_id"], "url": e["url"],
            "result": json.loads(e["result"]) if e.get("result") else None,
            "error": e.get("error") or None, "created": e["created"],
            "progress": {"stage": e["stage"], "done": int(e["done"]), "total": int(e["total"])},
        }

    def update_job(self, job_id, **fields):
        from azure.data.tables import UpdateMode
        ent = {"PartitionKey": "job", "RowKey": job_id}
        for k, v in fields.items():
            if k == "progress":
                ent.update(stage=v["stage"], done=int(v["done"]), total=int(v["total"]))
            elif k == "result":
                ent["result"] = json.dumps(v)
            elif k == "error":
                ent["error"] = v or ""
            else:
                ent[k] = v
        self.t.update_entity(ent, mode=UpdateMode.MERGE)

    # -- one running analysis per video ----------------------------------
    def find_running(self, video_id, max_age_s=600):
        from azure.core.exceptions import ResourceNotFoundError
        try:
            e = self.t.get_entity("running", video_id)
        except ResourceNotFoundError:
            return None
        if _now() - float(e["started"]) > max_age_s:
            return None
        j = self.get_job(e["job_id"])
        return e["job_id"] if j and j["status"] == "running" else None

    def set_running(self, video_id, job_id):
        from azure.data.tables import UpdateMode
        self.t.upsert_entity({"PartitionKey": "running", "RowKey": video_id,
                              "job_id": job_id, "started": _now()}, mode=UpdateMode.REPLACE)

    def clear_running(self, video_id, job_id):
        from azure.core.exceptions import ResourceNotFoundError
        try:
            e = self.t.get_entity("running", video_id)
            if e["job_id"] == job_id:
                self.t.delete_entity("running", video_id)
        except ResourceNotFoundError:
            pass

    # -- rate limit counters (optimistic concurrency) ------------------------
    def _incr(self, pk, rk):
        from azure.core import MatchConditions
        from azure.core.exceptions import (
            ResourceExistsError, ResourceModifiedError, ResourceNotFoundError)
        from azure.data.tables import UpdateMode
        for _ in range(10):
            try:
                e = self.t.get_entity(pk, rk)
            except ResourceNotFoundError:
                try:
                    self.t.create_entity({"PartitionKey": pk, "RowKey": rk, "count": 1})
                    return 1
                except ResourceExistsError:
                    continue
            n = int(e["count"]) + 1
            try:
                self.t.update_entity({"PartitionKey": pk, "RowKey": rk, "count": n},
                                     mode=UpdateMode.MERGE, etag=e.metadata["etag"],
                                     match_condition=MatchConditions.IfNotModified)
                return n
            except ResourceModifiedError:
                continue
        raise RuntimeError("could not update rate-limit counter")

    # -- retention -------------------------------------------------------
    def purge(self, older_than_days):
        """Delete every record older than N days (YouTube data retention + tidy)."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=older_than_days)
        n = 0
        for e in self.t.query_entities("Timestamp lt @c", parameters={"c": cutoff},
                                       select=["PartitionKey", "RowKey"]):
            self.t.delete_entity(e["PartitionKey"], e["RowKey"])
            n += 1
        return n
