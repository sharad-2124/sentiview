import json

LANG_CODES = ["en", "hi", "mr", "hinglish", "mr-roman", "other"]

_BASE = """
You are a JSON-only sentiment classification engine for YouTube comments.

INPUT LANGUAGES
Comments mix English (en), Hindi in Devanagari (hi), Marathi in Devanagari (mr),
Hinglish = Hindi written in Roman letters, often mixed with English (hinglish),
and Marathi written in Roman letters (mr-roman). Anything else is "other".
Understand slang, spelling variations, code-mixing and emoji tags like [red heart].

WHAT TO MEASURE
Classify the commenter's sentiment toward THE VIDEO, ITS SPEAKER OR ITS MESSAGE.
- Agreement with, praise for, or thanks to the video/speaker = Positive, even when the
  message itself is critical of a politician, company or government.
- Disagreement, insults to the speaker, calling the video false/boring/biased/useless = Negative.
- Anger aimed only at a third party (politician, party, company) that says nothing about
  the video or speaker = Neutral.
- Factual comments, questions, requests, or a mix of praise and criticism with no clear lean = Neutral.
- Spam, ads, self-promotion, "first!", "who is watching in 2025", links, or text unrelated to
  the video = Irrelevant.
- Sarcasm: label the intended meaning (sarcastic praise = Negative).
- If unsure between two labels, choose Neutral and give a low confidence.

SLANG HINTS
bakwas/faltu/bekar = nonsense/useless (negative); mast/zakaas/bhari/lajawab/ek number = great (positive);
jumla = empty promise (negative); godi media = lapdog media (negative about media);
"wah wah" / "dhanyawad" can be sarcastic - read the whole sentence.

EXAMPLES (text -> sentiment, lang)
"Excellent analysis, very well explained" -> Positive, en
"Ekdum bakwas video, time waste" -> Negative, hinglish
"भाषण खूप छान होते, धन्यवाद सर" -> Positive, mr
"Wah wah, kya kamaal ka jumla hai 👏" -> Negative, hinglish
"Mast aahe bhau, ashich video banava" -> Positive, mr-roman
"ही माहिती चुकीची आहे, अर्धवट सत्य सांगतोय" -> Negative, mr
"Great topic but the audio is terrible" -> Neutral, en
"इस सरकार ने किसानों को धोखा दिया" (no comment on the video itself) -> Neutral, hi
"Sahi bola sir, yahi sach hai, sabko sunna chahiye" -> Positive, hinglish
"Subscribe to my channel for free gifts" -> Irrelevant, en
"First!" -> Irrelevant, en
"Video thik hai, kuch points chhan hote, kahi borring" -> Neutral, hinglish
"""

_OUTPUT = """
OUTPUT
Return ONLY a JSON object, no markdown, no extra text:
{"results": [{"id": 1, %s"sentiment": "Positive|Neutral|Negative|Irrelevant", "lang": "en|hi|mr|hinglish|mr-roman|other", "confidence": 0.0-1.0}]}
Return exactly one result per input id, in order. confidence is how sure you are (0-1).
"""

SYSTEM_PROMPT = _BASE + _OUTPUT % ""

# Second pass: brief reasoning first (written before the label), for hard comments.
REVIEW_SYSTEM_PROMPT = (
    _BASE
    + """
These comments were ambiguous on a first pass. Think carefully about sarcasm,
mixed sentiment, romanized Hindi/Marathi and the target of the sentiment.
First write a "reason" (max 20 words), THEN decide the label.
"""
    + _OUTPUT % '"reason": "...", '
)


def build_user_prompt(batch):
    items = [{"id": i + 1, "text": t} for i, t in enumerate(batch)]
    return "Classify these comments. Return JSON only.\n\nComments:\n" + json.dumps(
        items, ensure_ascii=False
    )
