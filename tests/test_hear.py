"""Aaria Desk `freefall hear`: one spoken request, transcribed on this computer
by default (audio/hear.py)."""

from __future__ import annotations

import asyncio
import math
import struct
import types

import pytest

from freefall.audio import hear

RATE = 16000


def tone(seconds: float, amp: int = 8000) -> bytes:
    n = int(RATE * seconds)
    return b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * 220 * i / RATE))) for i in range(n))


def quiet(seconds: float) -> bytes:
    return b"\x00\x00" * int(RATE * seconds)


async def chunks_of(pcm: bytes, chunk_s: float = 0.03):
    step = int(RATE * chunk_s) * 2
    for i in range(0, len(pcm), step):
        yield pcm[i : i + step], RATE


def run(coro):
    return asyncio.run(coro)


def test_records_from_speech_start_until_a_pause():
    audio = quiet(0.5) + tone(1.0) + quiet(1.5) + tone(1.0)
    pcm, rate = run(hear.record_utterance(chunks_of(audio)))
    assert rate == RATE
    seconds = len(pcm) / 2 / RATE
    # the first spoken part plus the pause that ends it, not the second part
    assert 1.0 <= seconds < 2.6, seconds


def test_waits_only_so_long_for_speech():
    with pytest.raises(hear.NothingHeard, match="did not hear"):
        run(hear.record_utterance(chunks_of(quiet(3.0)), wait_s=1.0))


def test_stops_at_the_time_limit():
    pcm, _ = run(hear.record_utterance(chunks_of(tone(6.0)), max_s=2.0))
    assert len(pcm) / 2 / RATE <= 2.5


def test_returns_the_words_without_noise_tags():
    async def transcribe(pcm, rate):
        assert pcm and rate == RATE
        return "[BLANK_AUDIO] అబ్బాయికి కాల్ చెయ్యి"

    text = run(hear.hear_once(chunks_of(quiet(0.3) + tone(1.0) + quiet(1.2)), transcribe))
    assert text == "అబ్బాయికి కాల్ చెయ్యి"


def test_noise_only_is_nothing_heard():
    async def transcribe(pcm, rate):
        return "(coughing)"

    with pytest.raises(hear.NothingHeard, match="no words"):
        run(hear.hear_once(chunks_of(tone(1.0) + quiet(1.2)), transcribe))


def test_the_default_stays_on_this_computer_and_knows_telugu_and_hindi():
    from freefall.audio.local_speech import MODELS, is_local

    assert is_local(hear.DEFAULT_STT)
    assert hear.DEFAULT_STT in MODELS
    assert {"te", "hi", "en"} <= set(hear.AARIA_LANGUAGES)


def test_cli_says_what_to_do_when_the_model_is_not_downloaded(monkeypatch, capsys):
    from freefall.audio import local_speech

    monkeypatch.setattr(local_speech, "problem", lambda spec: f"The speech model {spec} is not downloaded.")
    args = types.SimpleNamespace(stt="", language="te", wait=8.0, max_seconds=15.0)
    assert hear.run(args) == 3
    assert "whisper:small is not downloaded" in capsys.readouterr().err


def test_cli_rejects_a_bad_language(capsys):
    args = types.SimpleNamespace(stt="", language="telugu!", wait=8.0, max_seconds=15.0)
    assert hear.run(args) == 2
    assert "unknown language" in capsys.readouterr().err


def test_cli_prints_only_the_words(monkeypatch, capsys):
    from freefall.audio import local_speech, sources, stt

    monkeypatch.setattr(local_speech, "problem", lambda spec: None)
    monkeypatch.setattr(sources, "mic_chunks", lambda: chunks_of(quiet(0.3) + tone(1.0) + quiet(1.2)))

    class Fake:
        async def transcribe(self, pcm, rate):
            return "open my pull requests"

    monkeypatch.setattr(stt, "make_stt", lambda spec, cfg: Fake())
    args = types.SimpleNamespace(stt="", language="", wait=8.0, max_seconds=15.0)
    assert hear.run(args) == 0
    assert capsys.readouterr().out == "open my pull requests\n"


def test_hear_is_a_cli_command():
    from freefall import cli

    parser = cli.build_parser() if hasattr(cli, "build_parser") else None
    if parser is None:
        pytest.skip("no parser factory to inspect")
    ns = parser.parse_args(["hear", "--language", "te"])
    assert ns.func is cli.cmd_hear and ns.language == "te"


def test_the_windows_launcher_listens_without_enter_and_asks_before_downloading():
    """21 Dec laptop test: the founder spoke at the task prompt and nothing
    happened, because listening needed Enter first. Now it listens at once and
    typing still works (a key pressed switches to typing)."""
    from pathlib import Path

    start = (Path(__file__).parents[1] / "clients/windows/packaging/freefall.cmd").read_text(encoding="ascii")
    ask = start[start.index(":ask\n") : start.index(":run_task")]
    assert '"%PY%" -I -B -m freefall.cli hear --or-type --wait 60 --language "%AARIA_LANGUAGE%"' in ask
    assert 'set /p "TASK=' not in start and "goto speak" not in start
    assert 'if not "%CODE%"=="0" goto ask' in ask and "goto run_task" in ask
    # exit 3 = the model is missing: ask first, download only on Y, then listen again
    assert 'if "%CODE%"=="3" goto need_model' in start
    dl = start.index("Download it now? (Y/N)")
    assert start.index('if /i not "%OK%"=="Y" goto ask', dl) < start.index("speech-model install whisper:small", dl)
    # the spoken words go to the client exactly like a typed task
    assert start.index(":run_task") < start.index('"!CLIENT!" !AARIA_MODE_ARG! --text "!TASK!"')
    assert "chcp 65001" in start, "Telugu and Hindi text must survive the console"


def test_hands_free_mode_is_off_unless_asked_and_loops_on_hey_aaria():
    from pathlib import Path

    start = (Path(__file__).parents[1] / "clients/windows/packaging/freefall.cmd").read_text(encoding="ascii")
    assert 'if /i "%AARIA_WAKE%"=="on" goto wake' in start
    wake = start[start.index(":wake\n") :]
    assert '"%PY%" -I -B -m freefall.cli hear --wake --language "%AARIA_LANGUAGE%"' in wake
    # no wake word available (exit 4): back to typing; anything else: listen again
    assert 'if "%CODE%"=="4" goto ask' in wake and 'if not "%CODE%"=="0" goto wake' in wake
    assert '"!CLIENT!" !AARIA_MODE_ARG! --text "!TASK!"' in wake


def test_a_silent_microphone_does_not_wait_forever(monkeypatch):
    """A blocked or missing microphone sends no chunks at all: give up and say why."""
    monkeypatch.setattr(hear, "GAP_S", 0.05)

    async def never():
        await asyncio.sleep(3600)
        yield b"", 16000

    with pytest.raises(hear.NothingHeard) as e:
        asyncio.run(hear.record_utterance(never(), wait_s=0.05))
    assert "microphone sent no sound" in str(e.value)


def test_a_microphone_that_stops_mid_utterance_gives_up(monkeypatch):
    monkeypatch.setattr(hear, "GAP_S", 0.05)

    async def then_stall():
        yield b"\x00\x00" * 320, 16000
        await asyncio.sleep(3600)
        yield b"", 16000

    with pytest.raises(hear.NothingHeard):
        asyncio.run(hear.record_utterance(then_stall(), wait_s=5))


def test_a_model_loop_is_not_taken_as_words():
    """Speaker echo or music can make the model loop on one syllable."""
    from freefall.audio.utterance import looks_runaway

    assert looks_runaway("మరి" + "లి" * 60)
    assert looks_runaway("the the the the the the the the the the")
    assert not looks_runaway("which PRs are ready")
    assert not looks_runaway("మెర్జ్ కి రెడీ ఉన్న పీఆర్లు ఏవి")
    assert not looks_runaway("हाँ, मर्ज करो")
    assert not looks_runaway("aaaa")


def test_hear_once_rejects_a_model_loop(monkeypatch):
    async def transcribe(pcm, rate):
        return "మరి" + "లి" * 80

    with pytest.raises(hear.NothingHeard) as e:
        run(hear.hear_once(chunks_of(quiet(0.3) + tone(1.0) + quiet(1.2)), transcribe))
    assert "no words" in str(e.value)


class _Keys:
    def __init__(self, after_s, line):
        self.t0, self.after_s, self.line = None, after_s, line

    def pressed(self):
        import time

        self.t0 = self.t0 or time.monotonic()
        return time.monotonic() - self.t0 >= self.after_s

    def read_line(self):
        return self.line


def test_speaking_wins_when_no_key_is_pressed():
    async def listen():
        await asyncio.sleep(0.05)
        return "what time is it"

    assert asyncio.run(hear.spoken_or_typed(listen(), _Keys(60, "x"))) == "what time is it"


def test_a_key_stops_listening_and_the_typed_line_wins():
    stopped = []

    async def listen():
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            stopped.append(True)
            raise
        return "never"

    assert asyncio.run(hear.spoken_or_typed(listen(), _Keys(0.1, "  open edprosys  "))) == "open edprosys"
    assert stopped == [True]


def test_nothing_heard_still_reaches_the_launcher():
    async def listen():
        raise hear.NothingHeard("I did not hear anything.")

    with pytest.raises(hear.NothingHeard):
        asyncio.run(hear.spoken_or_typed(listen(), None))


def test_hear_or_type_prints_the_typed_or_spoken_words(monkeypatch, capsys):
    from freefall.audio import local_speech, sources, stt

    monkeypatch.setattr(local_speech, "problem", lambda spec: None)
    monkeypatch.setattr(sources, "mic_chunks", lambda: chunks_of(quiet(0.3) + tone(1.0) + quiet(1.2)))

    class Fake:
        async def transcribe(self, pcm, rate):
            return "what time is it"

    monkeypatch.setattr(stt, "make_stt", lambda spec, cfg: Fake())
    monkeypatch.setattr(hear, "console_keys", lambda: None)
    args = types.SimpleNamespace(stt="", language="", wait=8.0, max_seconds=15.0, or_type=True)
    assert hear.run(args) == 0
    out = capsys.readouterr()
    assert out.out == "what time is it\n" and "speak now, or start typing" in out.err
