import json
import random
import time

from openai import (
    AzureOpenAI,
    APIError,
    BadRequestError,
)

from core.prompts import (
    SYSTEM_PROMPT,
    REVIEW_SYSTEM_PROMPT,
    LANG_CODES,
    build_user_prompt,
)

VALID_SENTIMENTS = {"Positive", "Neutral", "Negative", "Irrelevant"}
UNKNOWN = {"sentiment": "Unknown", "lang": "other", "confidence": 0.0}


class SentimentEngine:

    def __init__(self, settings):
        self.settings = settings
        self.client = AzureOpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
            api_version=settings.AZURE_OPENAI_API_VERSION,
        )
        self.model = settings.AZURE_OPENAI_MODEL
        self.review_model = settings.AZURE_OPENAI_REVIEW_MODEL

    # ---- public API -------------------------------------------------
    def analyze_batch(self, batch, usage=None):
        """First pass. Returns one dict per input text, in order."""
        return self._classify(batch, SYSTEM_PROMPT, self.model, "first-pass", usage)

    def review_batch(self, batch, usage=None):
        """Second pass for low-confidence comments (reasoning first)."""
        return self._classify(batch, REVIEW_SYSTEM_PROMPT, self.review_model, "review", usage)

    # ---- internals --------------------------------------------------
    def _call(self, batch, system_prompt, model, stage, usage):
        response = self.client.chat.completions.create(
            model=model,
            temperature=0,
            seed=self.settings.SEED,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": build_user_prompt(batch)},
            ],
        )
        # Record tokens before parsing: they were spent even if the reply is bad.
        if usage is not None:
            usage.record(stage, response.usage, len(batch))
        data = json.loads(response.choices[0].message.content)
        items = data["results"] if isinstance(data, dict) else data

        by_id = {int(it["id"]): it for it in items}
        expected = list(range(1, len(batch) + 1))
        if sorted(by_id) != expected:  # count / id check
            raise ValueError(f"expected ids {expected}, got {sorted(by_id)}")

        return [self._normalize(by_id[i]) for i in expected]

    @staticmethod
    def _normalize(item):
        sentiment = str(item["sentiment"]).strip().title()
        if sentiment not in VALID_SENTIMENTS:
            raise ValueError(f"bad sentiment {sentiment!r}")
        lang = str(item.get("lang", "other")).strip().lower()
        if lang not in LANG_CODES:
            lang = "other"
        try:
            conf = min(1.0, max(0.0, float(item.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        return {"sentiment": sentiment, "lang": lang, "confidence": conf,
                "reason": item.get("reason")}

    def _classify(self, batch, system_prompt, model, stage, usage):
        if not batch:
            return []

        for attempt in range(self.settings.MAX_RETRIES):
            try:
                return self._call(batch, system_prompt, model, stage, usage)
            except BadRequestError:
                break  # e.g. content filter: retrying won't help, split instead
            except (APIError, ValueError, KeyError, TypeError):
                time.sleep(min(2 ** attempt, 16) + random.random())

        # Persistent failure: split the batch to isolate the bad comment.
        if len(batch) > 1:
            mid = len(batch) // 2
            return (self._classify(batch[:mid], system_prompt, model, stage, usage)
                    + self._classify(batch[mid:], system_prompt, model, stage, usage))
        return [dict(UNKNOWN)]
