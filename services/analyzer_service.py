import math
import time

from core.usage import UsageTracker
from collections import Counter, defaultdict

LABELS = ["Positive", "Neutral", "Negative"]


def _pct(counter, total):
    return {k: round(v * 100 / total, 2) for k, v in counter.items()} if total else {}


class SentimentAnalyzerService:

    def __init__(self, engine, cleaner, settings):
        self.engine = engine
        self.cleaner = cleaner
        self.settings = settings

    @staticmethod
    def _chunks(lst, size):
        for i in range(0, len(lst), size):
            yield lst[i:i + size]

    def classify(self, texts, usage=None):
        """Two-pass classification. Returns one result dict per text."""
        results = []
        for batch in self._chunks(texts, self.settings.BATCH_SIZE):
            results.extend(self.engine.analyze_batch(batch, usage))
            time.sleep(self.settings.SLEEP_SECONDS)

        # Second pass: re-check low-confidence comments with a reasoning prompt.
        low = [i for i, r in enumerate(results)
               if r["sentiment"] != "Unknown" and r["confidence"] < self.settings.LOW_CONFIDENCE]
        for idxs in self._chunks(low, self.settings.REVIEW_BATCH_SIZE):
            reviewed = self.engine.review_batch([texts[i] for i in idxs], usage)
            for i, new in zip(idxs, reviewed):
                if new["sentiment"] != "Unknown":
                    results[i] = {**new, "rechecked": True}
            time.sleep(self.settings.SLEEP_SECONDS)
        return results, len(low)

    def analyze(self, comments):
        """comments: [{"text", "likes"}]."""
        cleaned = self.cleaner.clean(comments)
        texts = [c["text"] for c in cleaned]
        usage = UsageTracker()
        results, rechecked = self.classify(texts, usage)

        counts = Counter()
        weighted = defaultdict(float)
        langs = Counter()
        conf_sum = 0.0
        irrelevant = failed = 0

        for c, r in zip(cleaned, results):
            s = r["sentiment"]
            if s == "Unknown":
                failed += 1
            elif s == "Irrelevant":
                irrelevant += 1
            else:
                counts[s] += 1
                weighted[s] += 1 + math.log1p(c["likes"])   # dampened like-weight
                langs[r["lang"]] += 1
                conf_sum += r["confidence"]

        total = sum(counts.values())
        return {
            "analyzed": total,
            "irrelevant": irrelevant,
            "failed": failed,
            "rechecked": rechecked,
            "raw_counts": {k: counts.get(k, 0) for k in LABELS},
            "sentiment_distribution": _pct(counts, total),
            "weighted_distribution": _pct(weighted, sum(weighted.values())),
            "languages": _pct(langs, total),
            "avg_confidence": round(conf_sum / total, 3) if total else 0.0,
            "token_usage": usage.log_summary(f"{len(texts)} comments"),
        }
