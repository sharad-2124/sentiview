"""Measure sentiment accuracy on a labeled CSV (text,label,lang).

    python -m eval.evaluate                 # new pipeline
    python -m eval.evaluate --baseline      # original prompt, for comparison
    python -m eval.evaluate --file eval/my_testset.csv
"""
import argparse
import csv
import logging
from collections import Counter, defaultdict

from config.settings import Settings
from core.sentiment_engine import SentimentEngine
from core.text_cleaner import TextCleaner
from core.usage import UsageTracker
from services.analyzer_service import SentimentAnalyzerService

LABELS = ["Positive", "Neutral", "Negative", "Irrelevant"]


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def report(rows, preds, title):
    gold = [r["label"] for r in rows]
    n = len(rows)
    correct = sum(g == p for g, p in zip(gold, preds))
    print(f"\n=== {title} ===")
    print(f"Accuracy: {correct}/{n} = {100 * correct / n:.1f}%")

    print(f"\n{'class':<11}{'prec':>7}{'recall':>8}{'f1':>7}{'support':>9}")
    f1s = []
    for c in LABELS:
        tp = sum(g == c and p == c for g, p in zip(gold, preds))
        fp = sum(g != c and p == c for g, p in zip(gold, preds))
        fn = sum(g == c and p != c for g, p in zip(gold, preds))
        prec = tp / (tp + fp) if tp + fp else 0
        rec = tp / (tp + fn) if tp + fn else 0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0
        f1s.append(f1)
        print(f"{c:<11}{prec:>7.2f}{rec:>8.2f}{f1:>7.2f}{tp + fn:>9}")
    print(f"macro-F1: {sum(f1s) / len(f1s):.3f}")

    by_lang = defaultdict(lambda: [0, 0])
    for r, p in zip(rows, preds):
        by_lang[r["lang"]][1] += 1
        by_lang[r["lang"]][0] += r["label"] == p
    print("\nAccuracy by language:")
    for lang, (ok, tot) in by_lang.items():
        print(f"  {lang:<10}{ok}/{tot} = {100 * ok / tot:.0f}%")

    cm = Counter(zip(gold, preds))
    cols = LABELS + ["Unknown"]
    print("\nConfusion (rows=gold, cols=predicted):")
    print(f"{'':<11}" + "".join(f"{c[:8]:>10}" for c in cols))
    for g in LABELS:
        print(f"{g:<11}" + "".join(f"{cm[(g, c)]:>10}" for c in cols))

    wrong = [(r, p) for r, p in zip(rows, preds) if r["label"] != p]
    if wrong:
        print(f"\nMisclassified ({len(wrong)}):")
        for r, p in wrong:
            print(f"  [{r['lang']}] gold={r['label']} pred={p} :: {r['text'][:70]}")
    return correct / n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="eval/testset.csv")
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--batch-size", type=int, help="override BATCH_SIZE to compare")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)

    rows = load(a.file)
    settings = Settings()
    if a.batch_size:
        settings.BATCH_SIZE = a.batch_size
    engine = SentimentEngine(settings)
    texts = [TextCleaner.normalize(r["text"]) or r["text"] for r in rows]

    if a.baseline:
        from eval.baseline import classify_old
        preds = classify_old(engine, texts)
        report(rows, preds, "BASELINE (original prompt, 3 labels, batch 20)")
    else:
        service = SentimentAnalyzerService(engine, TextCleaner, settings)
        usage = UsageTracker()
        results, rechecked = service.classify(texts, usage)
        preds = [r["sentiment"] for r in results]
        report(rows, preds, f"NEW PIPELINE (rechecked {rechecked} low-confidence comments)")
        t = usage.summary()
        print(f"\nBatch size {settings.BATCH_SIZE} | Tokens: input={t['input_tokens']} "
              f"(cached={t['cached_input_tokens']}) output={t['output_tokens']} "
              f"total={t['total_tokens']} over {t['api_calls']} API calls")


if __name__ == "__main__":
    main()
