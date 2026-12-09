"""Build a draft labeled set from real videos for you to CORRECT by hand.

    python -m eval.make_testset URL1 URL2 ... [--n 60]

Writes eval/draft_labels.csv with the model's draft label. Open it, fix wrong
labels (and 'lang'), delete unusable rows, then save as eval/my_testset.csv and
run:  python -m eval.evaluate --file eval/my_testset.csv
Note: model-drafted labels are biased toward the model; only trust the set after
you have reviewed every row yourself.
"""
import argparse
import csv
import random

from config.settings import Settings
from core.youtube_client import YouTubeClient
from core.sentiment_engine import SentimentEngine
from core.text_cleaner import TextCleaner
from services.analyzer_service import SentimentAnalyzerService


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--n", type=int, default=60, help="comments per video")
    a = ap.parse_args()

    s = Settings()
    yt = YouTubeClient(s.YOUTUBE_API_KEY)
    service = SentimentAnalyzerService(SentimentEngine(s), TextCleaner, s)

    out = []
    for url in a.urls:
        comments = TextCleaner.clean(yt.fetch_comments(yt.extract_video_id(url), max_comments=300))
        random.seed(1)
        sample = random.sample(comments, min(a.n, len(comments)))
        results, _ = service.classify([c["text"] for c in sample])
        out += [(c["text"], r["sentiment"], r["lang"], f"{r['confidence']:.2f}")
                for c, r in zip(sample, results)]

    with open("eval/draft_labels.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["text", "label", "lang", "model_confidence"])
        w.writerows(out)
    print(f"Wrote {len(out)} rows to eval/draft_labels.csv - review and correct them.")


if __name__ == "__main__":
    main()
