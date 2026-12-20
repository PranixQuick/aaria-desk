"""AD-12: time and date come from the laptop's clock, never a model's guess."""

import asyncio
import json
from datetime import datetime

import pytest

from freefall import clock_answer as ca

NIGHT = datetime(2026, 12, 20, 22, 44)  # Sunday
MORNING = datetime(2026, 12, 21, 9, 0)  # Monday


@pytest.mark.parametrize(
    "text,what,lang",
    [
        ("what time is it", "time", "en"),
        ("Hey Aaria, what time is it?", "time", "en"),
        ("What's the time", "time", "en"),
        ("ఇప్పుడు సమయం ఎంత", "time", "te"),
        ("ippudu time entha", "time", "te"),
        ("अभी कितने बजे हैं", "time", "hi"),
        ("kitne baje hain?", "time", "hi"),
        ("what's today's date", "date", "en"),
        ("ఈరోజు తేదీ ఏమిటి", "date", "te"),
        ("आज कौन सा दिन है", "date", "hi"),
    ],
)
def test_short_time_and_date_questions_match(text, what, lang):
    assert ca.match(text) == ca.Ask(what, lang)


@pytest.mark.parametrize(
    "text", ["what time is the meeting", "set a timer for 5 minutes", "open the clock app", "", "time is money"]
)
def test_anything_else_goes_to_the_model(text):
    assert ca.match(text) is None


def test_english_time_is_the_real_clock():
    assert ca.answer(ca.Ask("time", "en"), NIGHT) == "It's 10:44 PM, Sunday 20 December."
    assert ca.answer(ca.Ask("time", "en"), MORNING) == "It's 9:00 AM, Monday 21 December."


def test_telugu_time_has_the_part_of_the_day_and_no_english():
    assert ca.answer(ca.Ask("time", "te"), NIGHT) == "ఇప్పుడు రాత్రి 10 గంటల 44 నిమిషాలు."
    assert ca.answer(ca.Ask("time", "te"), MORNING) == "ఇప్పుడు ఉదయం 9 గంటలు."


def test_hindi_time_has_the_part_of_the_day_and_no_english():
    assert ca.answer(ca.Ask("time", "hi"), NIGHT) == "अभी रात के 10 बजकर 44 मिनट हुए हैं।"
    assert ca.answer(ca.Ask("time", "hi"), MORNING) == "अभी सुबह के 9 बजे हैं।"
    assert "AM" not in ca.answer(ca.Ask("time", "hi"), MORNING)


def test_dates_in_each_language():
    assert ca.answer(ca.Ask("date", "en"), NIGHT) == "Today is Sunday, 20 December 2026."
    assert ca.answer(ca.Ask("date", "te"), NIGHT) == "ఈరోజు ఆదివారం, 20 డిసెంబర్ 2026."
    assert ca.answer(ca.Ask("date", "hi"), NIGHT) == "आज रविवार, 20 दिसंबर 2026 है।"


def test_the_session_says_the_clock_without_a_model():
    from freefall.config import Config
    from freefall.server.session import Session

    class WS:
        def __init__(self):
            self.sent = []

        async def send(self, data):
            self.sent.append(json.loads(data))

    async def go():
        ws = WS()
        s = Session(Config(provider="fake:demo", decider="local"), ws=ws)
        s.clock_answer = ca.Clock(now=lambda: NIGHT)
        try:
            await s.start("अभी कितने बजे हैं", user=True)
            await s.job
            said = [e["data"]["text"] for e in ws.sent if e["type"] == "say"]
            assert said[-1] == "अभी रात के 10 बजकर 44 मिनट हुए हैं।"
        finally:
            await s.close()

    asyncio.run(go())
