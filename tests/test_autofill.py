"""Aaria Desk password autofill on spoken approval (AD-5b)."""

from __future__ import annotations

import asyncio
import json

import pytest

from freefall import autofill as af


def run(c):
    return asyncio.run(c)


# ----------------------------------------------------------------- phrases
@pytest.mark.parametrize(
    "said",
    [
        "fill my password",
        "Hey Aaria, autofill the sign in.",
        "fill in my login please",
        "sign me in",
        "పాస్‌వర్డ్ ఫిల్ చెయ్యి",
        "పాస్ వర్డ్ నింపు",
        "पासवर्ड भरो",
    ],
)
def test_fill_phrases(said):
    assert af.match(said) == "fill"


@pytest.mark.parametrize("said", ["yes, fill it", "Yes fill it.", "అవును, ఫిల్ చెయ్యి", "हाँ, भरो"])
def test_approval_counts_only_while_a_fill_waits(said):
    assert af.match(said, pending=True) == "confirm"
    assert af.match(said) is None


@pytest.mark.parametrize("said", ["yes", "yes please", "okay", "fill it", "yes, merge it", "అవును", "हाँ"])
def test_a_bare_yes_is_never_an_approval(said):
    assert af.match(said, pending=True) != "confirm"


@pytest.mark.parametrize(
    "said", ["what is my password", "type my password", "fill my card number", "fill the form", "my password is x"]
)
def test_other_requests_are_not_fills(said):
    assert af.match(said) is None


def test_cancel_only_while_waiting():
    assert af.match("cancel", pending=True) == "cancel"
    assert af.match("వద్దు", pending=True) == "cancel"
    assert af.match("cancel") is None


@pytest.mark.parametrize(
    "keys,ok",
    [
        ("{DOWN}{ENTER}", True),
        ("^+l", True),
        ("{TAB}{TAB}{ENTER}", True),
        ("hunter2", False),
        ("abc", False),
        ("'); calc; ('", False),
        ("{DOWN} x", False),
    ],
)
def test_only_plain_key_codes_are_accepted(monkeypatch, keys, ok):
    monkeypatch.setenv(af.KEYS_ENV, keys)
    assert (af.keys_from_env() == keys) is ok


def test_default_keys(monkeypatch):
    monkeypatch.delenv(af.KEYS_ENV, raising=False)
    assert af.keys_from_env() == "{DOWN}{ENTER}"


# ----------------------------------------------------------------- filler
class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def filler(front=(42, "msedge"), result="sent", clock=None):
    sent = []

    async def probe():
        return front

    async def send(window, keys):
        sent.append((window, keys))
        return result

    f = af.Filler(now=clock or Clock(), probe=probe, send=send, keys=lambda: "{DOWN}{ENTER}", platform="win32")
    return f, sent


def test_fill_asks_then_the_approval_presses_only_the_autofill_keys():
    f, sent = filler()
    said = run(f.answer("fill", af.SIGN_IN))
    assert "say yes, fill it, within 30 seconds" in said and "never see or type the password" in said
    assert sent == [] and f.waiting()
    said = run(f.answer("confirm", af.SIGN_IN))
    assert said.startswith("Done.") and sent == [(42, "{DOWN}{ENTER}")] and not f.waiting()


def test_no_sign_in_page_no_fill():
    f, sent = filler()
    assert "don't see a sign-in page" in run(f.answer("fill", None))
    assert not f.waiting() and sent == []


@pytest.mark.parametrize("kind", ["fill", "confirm"])
def test_banking_pages_stay_with_the_founder(kind):
    f, sent = filler()
    run(f.answer("fill", af.SIGN_IN))
    said = run(f.answer(kind, af.BANKING))
    assert "stay with you" in said and sent == [] and not f.waiting()


def test_the_approval_expires_after_30_seconds():
    clock = Clock()
    f, sent = filler(clock=clock)
    run(f.answer("fill", af.SIGN_IN))
    clock.t += 31
    assert "Nothing is waiting" in run(f.answer("confirm", af.SIGN_IN)) and sent == []


def test_sign_in_page_gone_by_the_approval():
    f, sent = filler()
    run(f.answer("fill", af.SIGN_IN))
    assert "no longer in front" in run(f.answer("confirm", None)) and sent == []


def test_another_window_in_front_fills_nothing():
    f, sent = filler(result="moved")
    run(f.answer("fill", af.SIGN_IN))
    assert "filled nothing" in run(f.answer("confirm", af.SIGN_IN))


def test_cancel():
    f, sent = filler()
    run(f.answer("fill", af.SIGN_IN))
    assert run(f.answer("cancel", af.SIGN_IN)) == "Okay, I will not fill it."
    assert "Nothing is waiting" in run(f.answer("confirm", af.SIGN_IN)) and sent == []


def test_not_a_browser_needs_the_keys_setting(monkeypatch):
    monkeypatch.delenv(af.KEYS_ENV, raising=False)
    f, _ = filler(front=(7, "notepad"))
    assert "not in a browser" in run(f.answer("fill", af.SIGN_IN)) and not f.waiting()
    f, _ = filler(front=(7, "bitwarden"))
    assert "say yes, fill it" in run(f.answer("fill", af.PASSWORD_MANAGER))


def test_windows_only():
    f, _ = filler()
    f.platform = "darwin"
    assert "Windows only" in run(f.answer("fill", af.SIGN_IN))


def test_windows_send_refuses_unsafe_values():
    assert run(af.windows_send(1, "'; calc")) == "failed"
    assert run(af.windows_send("1; calc", "{ENTER}")) == "failed"


# ----------------------------------------------------------------- session
def test_the_session_fills_only_on_the_spoken_approval_and_only_for_the_founder():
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
        f, sent = filler()
        s.autofill = f
        said = lambda: [e["data"]["text"] for e in ws.sent if e["type"] == "say"]  # noqa: E731
        try:
            s.note_frames_held(af.SIGN_IN)
            await s.start("fill my password", user=True)
            await s.job
            assert "say yes, fill it" in said()[-1] and sent == []
            # a bare yes does nothing to the fill
            n = len(said())
            await s.start("yes, fill it", user=True)
            await s.job
            assert said()[-1].startswith("Done.") and len(sent) == 1 and len(said()) == n + 1
            # an MCP client or the model (user=False) can never reach it
            await s.start("fill my password", user=False)
            await asyncio.gather(s.job, return_exceptions=True)
            assert len(sent) == 1 and not f.waiting()
        finally:
            await s.close()

    asyncio.run(go())
