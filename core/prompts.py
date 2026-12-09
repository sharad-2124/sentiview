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
Comments are often written straight to the speaker ("you", "tumhi", "tum", "aapan") or about
the speaker's honesty, loyalty, motives or future. That counts as sentiment toward the speaker:
- Positive: praise, trust, thanks, good wishes, support, encouragement, agreement with the message.
- Negative: criticism, insults, mockery, distrust, accusing the speaker of opportunism, lying,
  confusion or betrayal, predicting their failure, warnings or threats ("we won't vote for you",
  "your party is finished", "stop fooling people"), or calling the video false/boring/biased/useless.
  Short blunt remarks addressed to the speaker ("enough now", "disgrace") are Negative.
- Neutral: no evaluative stance - questions, requests, facts, predictions or neutral advice, or
  anger aimed ONLY at someone else (a third party not being interviewed) with nothing said about
  the speaker or video. Mixed praise and criticism with no clear lean is Neutral too.
  Do NOT choose Neutral just because the comment is short, political or in Marathi/Hindi.
- Irrelevant: spam, ads, self-promotion, "first!", links, gibberish or unintelligible text,
  or text unrelated to the video.
- Sarcasm: label the intended meaning (sarcastic praise = Negative).
- If a comment could genuinely be read either way, choose Neutral with a low confidence.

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
"You keep making promises and never deliver anything" -> Negative, en
"तुम्ही फक्त भाषणं देता, प्रत्यक्षात काम शून्य, आता आमचा विश्वास संपला" -> Negative, mr
"Tum sirf bhashan dete ho, kaam kuch nahi, ab vote nahi milega" -> Negative, hinglish
"Tumhi satta sathi kahihi karal, amhala sagla mahit aahe" -> Negative, mr-roman
"Aapka bhavishya ujjwal hai, aise hi mehnat karte rahiye" -> Positive, hinglish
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
