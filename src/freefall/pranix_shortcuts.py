"""Aaria Desk instant commands for Pranix work (AD-6): a fixed list of phrases
in English, Telugu and Hindi that open a known page at once, with no model
call, no network and no key.

    check my PRs | open my pull requests | నా పీఆర్లు చూపించు | मेरे पीआर दिखाओ
        -> open "https://github.com/pulls"
    open QuickScanZ | QuickScanZ తెరువు | QuickScanZ खोलो   (any Pranix product)
        -> open "https://quickscanz.com"
    open Play Console | open Supabase | open Vercel | open GitHub
        -> that dashboard

The result is an ordinary `open` line: the session runs it through the same
safety gate and mode (dry-run, background, drive) as anything a model wrote.
Anything else returns None and goes on to the other instant commands, then the
model. Addresses here are fixed; nothing a user says becomes part of a URL.
"""

from __future__ import annotations

import re
import unicodedata

PRS_URL = "https://github.com/pulls"

# Name as people say it (lower case, spaces optional) -> page.
PLACES: dict[str, str] = {
    "quietkeep": "https://quietkeep.com",
    "quiet keep": "https://quietkeep.com",
    "cart2save": "https://cart2save.com",
    "cart to save": "https://cart2save.com",
    "cart 2 save": "https://cart2save.com",
    "edprosys": "https://edprosys.com",
    "ed pro sys": "https://edprosys.com",
    "edgridai": "https://edgridai.com",
    "edgrid ai": "https://edgridai.com",
    "edgrid": "https://edgridai.com",
    "insureupi": "https://insureupi.com",
    "insure upi": "https://insureupi.com",
    "quickscanz": "https://quickscanz.com",
    "quickscans": "https://quickscanz.com",
    "quick scans": "https://quickscanz.com",
    "quick scanz": "https://quickscanz.com",
    "easyvenuez": "https://easyvenuez.com",
    "easy venues": "https://easyvenuez.com",
    "easy venuez": "https://easyvenuez.com",
    "pranix": "https://pranixailabs.com",
    "pranix ai labs": "https://pranixailabs.com",
    "play console": "https://play.google.com/console",
    "google play console": "https://play.google.com/console",
    "supabase": "https://supabase.com/dashboard",
    "vercel": "https://vercel.com/dashboard",
    "github": "https://github.com",
}

_PRS = re.compile(
    r"^(?:(?:check|show|open|see|list)\s+)?(?:me\s+)?my\s+(?:open\s+)?(?:prs|pr's|pull\s+requests)$"
    r"|^(?:any\s+)?prs\s+(?:to\s+merge|waiting)$",
    re.I,
)
_PRS_TE = re.compile(r"^నా\s*(?:పీ\s*ఆర్(?:లు|స్)?|పుల్\s*రిక్వెస్ట్(?:లు|స్)?)\s*(?:చూపించు|చూపు|చెక్\s*చెయ్యి|తెరువు)$")
_PRS_HI = re.compile(r"^(?:मेरे|मेरी)\s*(?:पीआर|पी\s*आर|पुल\s*रिक्वेस्ट)\s*(?:दिखाओ|दिखाइए|खोलो|चेक\s*करो)$")

_OPEN_EN = re.compile(
    r"^(?:open|go\s+to|show)\s+(?:the\s+|my\s+)?(.+?)(?:\s+(?:website|site|dashboard|page|app))?$", re.I
)
_OPEN_TE = re.compile(r"^(.+?)\s*(?:తెరువు|ఓపెన్\s*చెయ్యి|ఓపెన్\s*చేయి|చూపించు)$")
_OPEN_HI = re.compile(r"^(.+?)\s*(?:खोलो|खोलिए|खोल\s*दो|ओपन\s*करो|दिखाओ)$")
# Written without zero-width joiners: _clean drops them from what was said.
_TRAIL_TE_HI = re.compile(r"\s*(?:వెబ్సైట్|సైట్|డాష్బోర్డ్|वेबसाइट|साइट|डैशबोर्ड)$")
_GREETING = re.compile(r"^(?:hey\s+)?(?:aaria|aria|ఆరియా|आरिया)[,\s]+", re.I)


def _clean(text: str) -> str:
    s = unicodedata.normalize("NFC", text).replace("\u200c", "").replace("\u200d", "")
    s = _GREETING.sub("", s.strip())
    s = re.sub(r"[.!?।]+$", "", s.strip()).strip()
    return " ".join(s.split())


def _place(name: str) -> str | None:
    key = " ".join(name.lower().replace("-", " ").split())
    return PLACES.get(key) or PLACES.get(key.replace(" ", ""))


def match(text: str) -> str | None:
    """The page this request opens, or None (not a Pranix instant command)."""
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > 120:
        return None
    s = _clean(text)
    if not s:
        return None
    if _PRS.match(s) or _PRS_TE.match(s) or _PRS_HI.match(s):
        return PRS_URL
    for rx in (_OPEN_EN, _OPEN_TE, _OPEN_HI):
        m = rx.match(s)
        if m:
            name = _TRAIL_TE_HI.sub("", m.group(1)).strip()
            url = _place(name)
            if url:
                return url
    return None
