import logging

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

_cache = {}


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/analyze")
def analyze(url: str):
    try:
        video_id = yt.extract_video_id(url)
    except ValueError as e:
        raise HTTPException(400, str(e))

    if video_id in _cache:
        return _cache[video_id]

    log.info("[analyze] video=%s", video_id)
    try:
        comments = yt.fetch_comments(video_id, max_comments=MAX_COMMENTS)
        if not comments:
            raise HTTPException(404, "No comments found (disabled or none yet)")
        analysis = service.analyze(comments)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, str(e))

    result = {
        "video_id": video_id,
        "video_url": url,
        "fetched": len(comments),
        "video_total_comments": yt.fetch_total_comments(video_id),
        # kept for backward compatibility with the first extension version
        "total_comments": analysis["analyzed"],
        **analysis,
    }
    _cache[video_id] = result
    return result
