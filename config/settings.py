import os
from dotenv import load_dotenv

load_dotenv("config.env")

class Settings:

    AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT")
    AZURE_OPENAI_API_KEY = os.getenv("AZURE_OPENAI_API_KEY")
    AZURE_OPENAI_API_VERSION = os.getenv("AZURE_OPENAI_API_VERSION")
    AZURE_OPENAI_MODEL = os.getenv("AZURE_OPENAI_MODEL_DEPLOYMENT_NAME")
    # Optional: a stronger deployment for the second-pass re-check of
    # low-confidence comments. Falls back to the main deployment.
    AZURE_OPENAI_REVIEW_MODEL = (
        os.getenv("AZURE_OPENAI_REVIEW_DEPLOYMENT_NAME") or AZURE_OPENAI_MODEL
    )

    YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")

    # Bigger batches = fewer calls and tokens (the fixed prompt is resent per call).
    # Measured on 281 real comments: 10 -> 36.9K tokens, 15 -> 28.5K, 20 -> 26.3K.
    BATCH_SIZE = int(os.getenv("SENTIVIEW_BATCH_SIZE", "15"))
    REVIEW_BATCH_SIZE = 5
    LOW_CONFIDENCE = 0.7       # below this -> second-pass review
    MAX_RETRIES = 4
    SEED = 42
    MAX_WORKERS = int(os.getenv("SENTIVIEW_MAX_WORKERS", "5"))  # parallel Azure calls
