"""Local development server. Same job logic as the Azure Functions app
(backend/handlers.py) but with in-memory state and a background thread
instead of a queue.   Run:  uvicorn server:app --port 8000"""
import logging
import threading

from fastapi import FastAPI, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.handlers import analyze_video, get_deps, job_status, process_job, start_job
from backend.store import MemoryStore
from core.youtube_client import YouTubeClient

logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

app = FastAPI(title="Sentiview API (local)")
# Only browser extensions may call this from a page context.
app.add_middleware(CORSMiddleware, allow_origin_regex=r"chrome-extension://.*",
                   allow_methods=["*"], allow_headers=["*"])

store = MemoryStore()


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/jobs")
def create_job(url: str, x_sentiview_client: str = Header(default="")):
    status, body, enqueue = start_job(store, x_sentiview_client, url)   # no limits locally
    if enqueue:
        threading.Thread(target=process_job, args=(store, get_deps(), enqueue), daemon=True).start()
    return JSONResponse(body, status_code=status)


@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    status, body = job_status(store, job_id)
    return JSONResponse(body, status_code=status)


@app.get("/analyze")
def analyze(url: str):
    """Blocking version (for curl / scripts)."""
    try:
        video_id = YouTubeClient.extract_video_id(url)
    except ValueError as e:
        return JSONResponse({"detail": str(e)}, status_code=400)
    cached = store.get_cache(video_id, 30)
    if cached:
        return cached
    try:
        result = analyze_video(get_deps(), video_id, url, lambda *a: None)
    except LookupError as e:
        return JSONResponse({"detail": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"detail": str(e)}, status_code=502)
    store.set_cache(video_id, result)
    return result
