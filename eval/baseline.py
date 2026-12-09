"""The ORIGINAL 3-line prompt, kept only to measure improvement against."""
import json

OLD_SYSTEM = """
You are a JSON-only sentiment classification engine.

Rules:
- Respond ONLY with valid JSON
- Do NOT include explanations
- Do NOT use markdown
- Do NOT add text before or after JSON
- Return exactly an array of objects

Allowed sentiments:
Positive, Negative, Neutral
"""

OLD_USER = """
Classify each comment as Positive, Negative, or Neutral.

Return ONLY valid JSON array like:

[
  {{"comment": "...", "sentiment": "Positive"}}
]

Comments:
{comments}
"""


def classify_old(engine, texts, batch_size=20):
    out = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]
        resp = engine.client.chat.completions.create(
            model=engine.model, temperature=0,
            messages=[{"role": "system", "content": OLD_SYSTEM},
                      {"role": "user", "content": OLD_USER.format(
                          comments=json.dumps(batch, ensure_ascii=False))}])
        r = resp.choices[0].message.content.strip()
        parsed = json.loads(r[r.find("["): r.rfind("]") + 1])
        labels = [p["sentiment"] for p in parsed]
        labels += ["Unknown"] * (len(batch) - len(labels))   # dropped items
        out.extend(labels[:len(batch)])
    return out
