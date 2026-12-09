import re
import emoji

URL_RE = re.compile(r"https?://\S+|www\.\S+")
MENTION_RE = re.compile(r"@[\w.\-]+")
WORD_RE = re.compile(r"\w", re.UNICODE)


class TextCleaner:
    """Normalizes comments. Keeps emoji meaning (as [text] tags) and short
    comments; drops only empty/link-only ones and duplicates."""

    @staticmethod
    def emojis_to_text(text):
        # "❤️" -> " [red heart] " so the model still sees the sentiment
        return emoji.demojize(text, delimiters=(" [", "] "), language="en").replace("_", " ")

    @classmethod
    def normalize(cls, text):
        text = URL_RE.sub(" ", text)
        text = MENTION_RE.sub(" ", text)
        text = cls.emojis_to_text(text)
        return re.sub(r"\s+", " ", text).strip()

    @classmethod
    def clean(cls, comments):
        """comments: list of {"text", "likes"}. Returns cleaned, de-duplicated list."""
        seen = {}
        for c in comments:
            text = cls.normalize(c["text"])
            if not WORD_RE.search(text):   # nothing left but punctuation
                continue
            key = text.lower()
            likes = c.get("likes", 0)
            if key in seen:                # copy-paste duplicate: keep the most-liked
                seen[key]["likes"] = max(seen[key]["likes"], likes)
            else:
                seen[key] = {"text": text, "likes": likes}
        return list(seen.values())
