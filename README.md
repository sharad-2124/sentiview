# 📊 Sentiview — AI-Powered YouTube Sentiment Analytics

Sentiview analyzes the comments of a YouTube video with **Azure OpenAI** and reports
Positive / Neutral / Negative percentages. It ships as:

* a **Python backend** that fetches and classifies comments - **Azure Functions** in production (queue worker + Table Storage, see `DEPLOY.md`) and a FastAPI server for local development, and
* a **Chrome extension** that opens on any `youtube.com/watch` page, runs automatically and shows the report in a draggable, collapsible panel.

It is built for **English, Hindi, Marathi, Hinglish and Roman-script Marathi** comments.

## How it works

```
YouTube video ─▶ YouTubeClient ─▶ TextCleaner ─▶ SentimentEngine (pass 1) ─▶ low confidence? ─▶ SentimentEngine (pass 2: review)
                                                                                      │
                                                         SentimentAnalyzerService ◀──┘ ─▶ JSON report
```

1. **YouTubeClient** – top comments by relevance (plus inline replies and like counts), and the video's real total comment count.
2. **TextCleaner** – strips URLs/@mentions, turns emoji into text (`❤️` → `[red heart]`) so their sentiment is kept, keeps short comments, removes duplicates.
3. **SentimentEngine** – batches of 10 comments, numbered input, JSON-mode output (`id`, `sentiment`, `lang`, `confidence`). Validates the returned ids, retries with backoff, and splits a failing batch to isolate the bad comment.
4. **Second pass** – comments under 0.7 confidence are re-classified with a prompt that writes a short reason before the label (optionally on a stronger deployment).
5. **AnalyzerService** – aggregates counts, percentages, a likes-weighted view, language mix, average confidence and token usage.

### What is measured
Sentiment **toward the video, its speaker or its message** (not toward third parties):
agreement with a critical video = Positive; anger at a politician that says nothing about the video = Neutral;
spam / "first!" = `Irrelevant` (excluded from the percentages). Edit the rules in `core/prompts.py`.

## Project structure

```
sentiview/
├── core/            youtube_client.py, text_cleaner.py, sentiment_engine.py, prompts.py, usage.py
├── services/        analyzer_service.py
├── config/          settings.py
├── extension/       Chrome extension (manifest.json, content.js/css, background.js, icons/)
├── eval/            testset.csv, evaluate.py, make_testset.py, baseline.py
├── function_app.py  Azure Functions app (HTTP + queue worker + daily purge)
├── backend/         job logic (handlers.py) and state stores (store.py: memory / Azure Table Storage)
├── tests/           backend tests
├── scripts/         package_extension.py (build the store zip for your deployed API)
├── DEPLOY.md        step-by-step Azure Functions deployment
├── server.py        local FastAPI dev server (same logic, in-memory state)
├── main.py          CLI entry point
└── config.env       secrets (NOT committed)
```

## Setup

```bash
python3 -m venv myenv && source myenv/bin/activate
pip install -r requirements-local.txt     # local dev (adds FastAPI); production uses requirements.txt
```

Create `config.env` in the project root (it is git-ignored):

```env
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/
AZURE_OPENAI_API_KEY=your_key_here
AZURE_OPENAI_API_VERSION=2025-04-01-preview
AZURE_OPENAI_MODEL_DEPLOYMENT_NAME=your-deployment-name
# optional: stronger deployment for the second-pass review
AZURE_OPENAI_REVIEW_DEPLOYMENT_NAME=
YOUTUBE_API_KEY=your_youtube_api_key
```

`AZURE_OPENAI_MODEL_DEPLOYMENT_NAME` is your Azure *deployment* name (any chat model deployed there, e.g. GPT-4o or GPT-5.1).
Keys stay on the server — never put them in the extension.

## Use it

### Chrome extension
1. Start the backend: `uvicorn server:app --port 8000`
2. Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, choose the `extension/` folder.
3. Open any YouTube video. The panel analyzes it automatically (about a minute for ~300 comments).

Panel: drag the header to move it, **–** to collapse, **✕** to close; toggle **By comments / By likes**.
In development the extension talks to `localhost:8000` (`extension/config.js`). To publish it, deploy the backend (`DEPLOY.md`) and build the store zip with
`python scripts/package_extension.py --api-url https://<your-app>.azurewebsites.net`.

### Command line
```bash
python main.py "https://www.youtube.com/watch?v=VIDEO_ID"   # also writes data/sentiment_result.json
```

### Example output
```json
{
  "fetched": 300,
  "video_total_comments": 364,
  "analyzed": 269,
  "irrelevant": 12,
  "raw_counts": {"Positive": 165, "Neutral": 92, "Negative": 12},
  "sentiment_distribution": {"Positive": 61.34, "Neutral": 34.2, "Negative": 4.46},
  "weighted_distribution": {"Positive": 62.09, "Neutral": 33.55, "Negative": 4.36},
  "languages": {"en": 92.57, "hinglish": 4.83, "other": 1.86, "hi": 0.74},
  "avg_confidence": 0.924,
  "token_usage": {"input_tokens": 30516, "output_tokens": 6266, "total_tokens": 36782, "api_calls": 31}
}
```

## Token logging
Each API call and each analysis is logged by the server:
```
[tokens] first-pass  10 comments | input=1320  output=209   total=1529
[tokens] TOTAL (281 comments) | 31 API calls | input=30516 output=6266 total=36782
```
A ~300-comment video uses roughly 35–40K tokens.

## Measuring accuracy
```bash
python -m eval.evaluate                # accuracy, per-class precision/recall/F1, per-language, confusion matrix
python -m eval.evaluate --baseline     # the original 3-line prompt, for comparison
python -m eval.make_testset URL1 URL2  # draft labels from real comments for you to correct by hand
python -m eval.evaluate --file eval/my_testset.csv
```
`eval/testset.csv` is a small (46-row) hand-written seed set — a rough signal only
(80.4% → 95.7% accuracy vs. the original prompt on it). Build a larger set from your own videos before trusting the numbers.

## Known limitations
* Sarcasm, especially in romanized text, is still sometimes misread.
* Only the top ~300 comments by relevance are analyzed; the result is an estimate.
* Local dev server keeps state in memory (lost on restart); the Azure deployment stores jobs, cache (30 days) and rate-limit counters in Table Storage.
* Rate limits are per anonymous install id plus a global daily cap - cost protection, not authentication.
