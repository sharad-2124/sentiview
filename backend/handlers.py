"""Hosting-independent job logic, shared by the Azure Functions app and the
local FastAPI server (so there is one code path to test)."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from config.settings import Settings
from core.sentiment_engine import SentimentEngine
from core.text_cleaner import TextCleaner
from core.youtube_client import YouTubeClient, YouTubeError
from services.analyzer_service import SentimentAnalyzerService

log = logging.getLogger("sentiview")

MAX_COMMENTS = 300
CACHE_MAX_AGE_DAYS = 30        # keep YouTube API data no longer than this

MSG_HOURLY = "You've reached the hourly limit. Please try again later."
MSG_DAILY = "Sentiview has reached today's capacity. Please try again tomorrow."
MSG_FAILED = "Analysis failed. Please try again in a moment."


class Deps:
    def __init__(self, yt, service):
        self.yt, self.service = yt, service


@lru_cache(maxsize=1)
def get_deps():
    s = Settings()
    return Deps(YouTubeClient(s.YOUTUBE_API_KEY),
                SentimentAnalyzerService(SentimentEngine(s), TextCleaner, s))


_io = ThreadPoolExecutor(max_workers=4)


def analyze_video(deps, video_id, url, progress):
    """Fetch + analyze one video; returns the result dict."""
    t0 = time.time()
    progress("fetching", 0, 0)
    total_future = _io.submit(deps.yt.fetch_total_comments, video_id)
    comments = deps.yt.fetch_comments(video_id, max_comments=MAX_COMMENTS)
    if not comments:
        raise LookupError("No comments found (disabled or none yet)")
    t_fetch = time.time() - t0

    analysis = deps.service.analyze(comments, progress)
    elapsed = time.time() - t0
    log.info("[analyze] video=%s done in %.1fs (fetch %.1fs, classify %.1fs)",
             video_id, elapsed, t_fetch, elapsed - t_fetch)
    return {
        "video_id": video_id,
        "video_url": url,
        "fetched": len(comments),
        "video_total_comments": total_future.result(),
        "total_comments": analysis["analyzed"],   # backward compatibility
        "elapsed_seconds": round(elapsed, 1),
        **analysis,
    }


def start_job(store, client_id, url, hourly=0, daily=0):
    """Returns (http_status, body, job_id_to_enqueue_or_None)."""
    try:
        video_id = YouTubeClient.extract_video_id(url)
    except ValueError as e:
        return 400, {"detail": str(e)}, None

    cached = store.get_cache(video_id, CACHE_MAX_AGE_DAYS)
    if cached:                                   # free: no limit, no queue
        return 200, {"job_id": store.create_job(video_id, url, "done", cached)}, None

    running = store.find_running(video_id)       # join an analysis already in progress
    if running:
        return 200, {"job_id": running}, None

    reason = store.hit_rate_limit(client_id or "anonymous", hourly, daily)
    if reason:
        return 429, {"detail": MSG_HOURLY if reason == "hourly" else MSG_DAILY}, None

    job_id = store.create_job(video_id, url)
    store.set_running(video_id, job_id)
    log.info("[analyze] video=%s started (job %s)", video_id, job_id[:8])
    return 202, {"job_id": job_id}, job_id


def job_status(store, job_id):
    job = store.get_job(job_id)
    if not job:
        return 404, {"detail": "Unknown job"}
    body = {"status": job["status"], "progress": job["progress"]}
    if job["status"] == "done":
        body["result"] = job["result"]
    if job["status"] == "error":
        body["error"] = job["error"]
    return 200, body


def process_job(store, deps, job_id, min_interval=0.5):
    """Run the analysis for a queued job, writing progress to the store."""
    job = store.get_job(job_id)
    if not job or job["status"] != "running":
        return                                   # already finished / duplicate message
    video_id, url = job["video_id"], job["url"]

    lock, last = threading.Lock(), [0.0]

    def progress(stage, done=0, total=0):
        with lock:
            now = time.monotonic()
            if stage == "analyzing" and 0 < done < total and now - last[0] < min_interval:
                return                           # throttle storage writes
            last[0] = now
        store.update_job(job_id, progress={"stage": stage, "done": done, "total": total})

    try:
        result = analyze_video(deps, video_id, url, progress)
        store.set_cache(video_id, result)
        store.update_job(job_id, status="done", result=result,
                         progress={"stage": "done", "done": 0, "total": 0})
    except (LookupError, YouTubeError) as e:     # safe to show to the user
        store.update_job(job_id, status="error", error=str(e))
    except Exception:
        log.exception("[analyze] video=%s failed", video_id)
        store.update_job(job_id, status="error", error=MSG_FAILED)
    finally:
        store.clear_running(video_id, job_id)
