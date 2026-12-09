import json
import logging
import os
import sys

from config.settings import Settings
from core.youtube_client import YouTubeClient
from core.sentiment_engine import SentimentEngine
from core.text_cleaner import TextCleaner
from services.analyzer_service import SentimentAnalyzerService

VIDEO_URL = "https://www.youtube.com/watch?v=5i2Hn8OG94o&t=18s"
MAX_COMMENTS = 300


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    url = sys.argv[1] if len(sys.argv) > 1 else VIDEO_URL

    settings = Settings()
    yt = YouTubeClient(settings.YOUTUBE_API_KEY)
    engine = SentimentEngine(settings)
    service = SentimentAnalyzerService(engine, TextCleaner, settings)

    video_id = yt.extract_video_id(url)
    comments = yt.fetch_comments(video_id, max_comments=MAX_COMMENTS)

    output = {
        "video_url": url,
        "fetched": len(comments),
        "video_total_comments": yt.fetch_total_comments(video_id),
        **service.analyze(comments),
    }

    os.makedirs("data", exist_ok=True)
    with open("data/sentiment_result.json", "w") as f:
        json.dump(output, f, indent=2)

    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
