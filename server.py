import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from config.settings import Settings
from core.youtube_client import YouTubeClient
from core.sentiment_engine import SentimentEngine
from core.text_cleaner import TextCleaner
from services.analyzer_service import SentimentAnalyzerService

logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("sentiview")

MAX_COMMENTS = 300  # cap cost/latency per video

app = FastAPI(title="Sentiview API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

settings = Settings()
yt = YouTubeClient(settings.YOUTUBE_API_KEY)
engine = SentimentEngine(settings)
service = SentimentAnalyzerService(engine, TextCleaner, settings)

_cache = {}        # video_id -> finished result
_jobs = {}         # job_id -> job dict
_running = {}      # video_id -> job_id (so tabs/navigation share one analysis)
_lock = threading.Lock()
_io = ThreadPoolExecutor(max_workers=4)   # for the small total-count lookup


def _analyze(video_id, url, progress):
    """Fetch + analyze one video. Returns the result dict (also cached)."""
    t0 = time.time()
    progress("fetching", 0, 0)
    total_future = _io.submit(yt.fetch_total_comments, video_id)
    comments = yt.fetch_comments(video_id, max_comments=MAX_COMMENTS)
    if not comments:
        raise LookupError("No comments found (disabled or none yet)")
    t_fetch = time.time() - t0

    analysis = service.analyze(comments, progress)
    elapsed = time.time() - t0

    result = {
        "video_id": video_id,
        "video_url": url,
        "fetched": len(comments),
        "video_total_comments": total_future.result(),
        "total_comments": analysis["analyzed"],   # backward compatibility
        "elapsed_seconds": round(elapsed, 1),
        **analysis,
    }
    log.info("[analyze] video=%s done in %.1fs (fetch %.1fs, classify %.1fs)",
             video_id, elapsed, t_fetch, elapsed - t_fetch)
    _cache[video_id] = result
    return result


def _run_job(job, video_id, url):
    def progress(stage, done=0, total=0):
        job["progress"] = {"stage": stage, "done": done, "total": total}
    try:
        job["result"] = _analyze(video_id, url, progress)
        job["status"] = "done"
    except Exception as e:
        log.exception("[analyze] video=%s failed", video_id)
        job["error"] = str(e)
        job["status"] = "error"
    finally:
        job["finished"] = time.time()
        with _lock:
            _running.pop(video_id, None)


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/jobs")
def start_job(url: str):
    """Start (or join) an analysis. Returns a job id to poll."""
    try:
        video_id = yt.extract_video_id(url)
    except ValueError as e:
        raise HTTPException(400, str(e))

    with _lock:
        # drop jobs finished more than 30 minutes ago
        for jid in [j for j, v in _jobs.items() if v.get("finished") and time.time() - v["finished"] > 1800]:
            _jobs.pop(jid, None)

        if video_id in _cache:
            jid = uuid.uuid4().hex
            _jobs[jid] = {"status": "done", "result": _cache[video_id],
                          "progress": {"stage": "done", "done": 0, "total": 0},
                          "finished": time.time()}
            return {"job_id": jid}
        if video_id in _running:
            return {"job_id": _running[video_id]}

        jid = uuid.uuid4().hex
        job = {"status": "running", "progress": {"stage": "fetching", "done": 0, "total": 0}}
        _jobs[jid] = job
        _running[video_id] = jid

    log.info("[analyze] video=%s started (job %s)", video_id, jid[:8])
    threading.Thread(target=_run_job, args=(job, video_id, url), daemon=True).start()
    return {"job_id": jid}


@app.get("/jobs/{job_id}")
def job_status(job_id: str):
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return {k: job[k] for k in ("status", "progress", "result", "error") if k in job}


@app.get("/analyze")
def analyze(url: str):
    """Blocking version (kept for scripts / curl)."""
    try:
        video_id = yt.extract_video_id(url)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if video_id in _cache:
        return _cache[video_id]
    try:
        return _analyze(video_id, url, lambda *a: None)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(502, str(e))
