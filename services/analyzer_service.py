import math
import threading
from concurrent.futures import ThreadPoolExecutor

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
        # One pool shared by all requests: caps concurrent Azure calls globally.
        self.pool = ThreadPoolExecutor(max_workers=settings.MAX_WORKERS)

    @staticmethod
    def _chunks(lst, size):
        for i in range(0, len(lst), size):
            yield lst[i:i + size]

    def _run_parallel(self, fn, batches, on_done=None):
        """Run fn(batch) for every batch on the shared pool; results keep input order."""
        futures = [self.pool.submit(fn, b) for b in batches]
        if on_done:
            for f, b in zip(futures, batches):
                f.add_done_callback(lambda _f, n=len(b): on_done(n))
        return [f.result() for f in futures]

    def classify(self, texts, usage=None, progress=None):
        """Two-pass classification, batches run in parallel.
        progress(stage, done, total) is called as batches finish."""
        total = len(texts)
        lock, done = threading.Lock(), [0]

        def bump(n):
            with lock:
                done[0] += n
                if progress:
                    progress("analyzing", done[0], total)

        if progress:
            progress("analyzing", 0, total)
        batches = list(self._chunks(texts, self.settings.BATCH_SIZE))
        parts = self._run_parallel(lambda b: self.engine.analyze_batch(b, usage), batches, bump)
        results = [r for part in parts for r in part]

        # Second pass: re-check low-confidence comments with a reasoning prompt.
        low = [i for i, r in enumerate(results)
               if r["sentiment"] != "Unknown" and r["confidence"] < self.settings.LOW_CONFIDENCE]
        if low:
            if progress:
                progress("rechecking", total, total)
            groups = list(self._chunks(low, self.settings.REVIEW_BATCH_SIZE))
            reviewed = self._run_parallel(
                lambda idxs: self.engine.review_batch([texts[i] for i in idxs], usage), groups)
            for idxs, new_results in zip(groups, reviewed):
                for i, new in zip(idxs, new_results):
                    if new["sentiment"] != "Unknown":
                        results[i] = {**new, "rechecked": True}
        return results, len(low)

    def analyze(self, comments, progress=None):
        """comments: [{"text", "likes"}]."""
        cleaned = self.cleaner.clean(comments)
        texts = [c["text"] for c in cleaned]
        usage = UsageTracker()
        results, rechecked = self.classify(texts, usage, progress)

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
