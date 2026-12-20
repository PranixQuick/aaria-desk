"""Aaria Desk: time and date questions answered from the laptop's own clock.

The AI model is never told the time, so "what time is it" got a guess
("10:44 AM" at 10:44 PM, laptop test 20 Dec 2026). These questions are now
answered here, before any model call, in the language they were asked in:

    what time is it | what's the time | time please
    ఇప్పుడు సమయం ఎంత | టైం ఎంత | ippudu time entha
    अभी कितने बजे हैं | समय क्या है | kitne baje hain
        -> the time now, with the part of the day
    what's the date | what day is it | ఈరోజు తేదీ ఏమిటి | आज की तारीख क्या है
        -> today's weekday and date

Only these short, whole questions match ("what time is the meeting" does
not). No network, model or key is involved.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

_POLITE = re.compile(r"^(?:(?:hey|hi|ok)\s+)?(?:aaria|aria|freefall)\s*,?\s*", re.I)
_PUNCT = re.compile(r"[?.!,।]+")
_SPACE = re.compile(r"\s+")

_TIME = {
    "en": {
        "what time is it",
        "what time is it now",
        "what's the time",
        "whats the time",
        "what is the time",
        "what is the time now",
        "what's the time now",
        "tell me the time",
        "time please",
        "the time",
        "time now",
        "current time",
        "what time",
        "what is the current time",
    },
    "te": {
        "ఇప్పుడు సమయం ఎంత",
        "సమయం ఎంత",
        "టైం ఎంత",
        "టైమ్ ఎంత",
        "ఇప్పుడు టైం ఎంత",
        "ఇప్పుడు టైమ్ ఎంత",
        "ఇప్పుడు ఎన్ని గంటలు",
        "ఎన్ని గంటలు",
        "ippudu time entha",
        "time entha",
        "samayam entha",
        "ippudu samayam entha",
        "enni gantalu",
    },
    "hi": {
        "अभी कितने बजे हैं",
        "कितने बजे हैं",
        "कितने बजे है",
        "अभी कितने बजे है",
        "समय क्या है",
        "टाइम क्या है",
        "अभी समय क्या है",
        "अभी टाइम क्या है",
        "kitne baje hain",
        "kitne baje hai",
        "abhi kitne baje hain",
        "time kya hai",
        "samay kya hai",
    },
}
_DATE = {
    "en": {
        "what's the date",
        "whats the date",
        "what is the date",
        "what's today's date",
        "what is today's date",
        "what's the date today",
        "what is the date today",
        "what day is it",
        "what day is it today",
        "today's date",
        "what is today",
    },
    "te": {
        "ఈరోజు తేదీ ఏమిటి",
        "ఈరోజు తేదీ ఎంత",
        "ఇవాళ తేదీ ఎంత",
        "ఇవాళ ఏ రోజు",
        "ఈరోజు ఏ రోజు",
        "తేదీ ఎంత",
        "ivala date entha",
        "eeroju date entha",
    },
    "hi": {
        "आज की तारीख क्या है",
        "आज क्या तारीख है",
        "आज कौन सा दिन है",
        "आज कौनसा दिन है",
        "तारीख क्या है",
        "aaj ki tareekh kya hai",
        "aaj kaun sa din hai",
        "aaj date kya hai",
    },
}

_MONTH = {
    "en": [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ],
    "te": ["జనవరి", "ఫిబ్రవరి", "మార్చి", "ఏప్రిల్", "మే", "జూన్", "జులై", "ఆగస్టు", "సెప్టెంబర్", "అక్టోబర్", "నవంబర్", "డిసెంబర్"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
}
_DAY = {  # Monday first, as datetime.weekday()
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "te": ["సోమవారం", "మంగళవారం", "బుధవారం", "గురువారం", "శుక్రవారం", "శనివారం", "ఆదివారం"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
}


@dataclass(frozen=True)
class Ask:
    what: str  # "time" or "date"
    lang: str  # "en", "te" or "hi"


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "").strip().lower().replace("’", "'")
    t = _POLITE.sub("", t)
    t = _PUNCT.sub(" ", t)
    return _SPACE.sub(" ", t).strip()


def match(text: str) -> Ask | None:
    t = _norm(text)
    if not t or len(t) > 60:
        return None
    for what, table in (("time", _TIME), ("date", _DATE)):
        for lang, phrases in table.items():
            if t in phrases:
                return Ask(what, lang)
    return None


def _part_of_day(hour: int, lang: str) -> str:
    if lang == "te":
        return "ఉదయం" if 4 <= hour < 12 else "మధ్యాహ్నం" if hour < 16 else "సాయంత్రం" if hour < 19 else "రాత్రి"
    if lang == "hi":
        return "सुबह" if 4 <= hour < 12 else "दोपहर" if hour < 16 else "शाम" if hour < 19 else "रात"
    return ""


def answer(ask: Ask, now: datetime) -> str:
    h12 = now.hour % 12 or 12
    m = now.minute
    day = _DAY[ask.lang][now.weekday()]
    month = _MONTH[ask.lang][now.month - 1]
    if ask.what == "date":
        if ask.lang == "te":
            return f"ఈరోజు {day}, {now.day} {month} {now.year}."
        if ask.lang == "hi":
            return f"आज {day}, {now.day} {month} {now.year} है।"
        return f"Today is {day}, {now.day} {month} {now.year}."
    part = _part_of_day(now.hour, ask.lang)
    if ask.lang == "te":
        return f"ఇప్పుడు {part} {h12} గంటలు." if m == 0 else f"ఇప్పుడు {part} {h12} గంటల {m} నిమిషాలు."
    if ask.lang == "hi":
        return f"अभी {part} के {h12} बजे हैं।" if m == 0 else f"अभी {part} के {h12} बजकर {m} मिनट हुए हैं।"
    ampm = "AM" if now.hour < 12 else "PM"
    return f"It's {h12}:{m:02d} {ampm}, {day} {now.day} {month}."


class Clock:
    """The session's hook: `answer` is awaited like the other Pranix answers."""

    def __init__(self, now=None):
        self._now = now or (lambda: datetime.now().astimezone())

    async def answer(self, ask: Ask) -> str:
        return answer(ask, self._now())
