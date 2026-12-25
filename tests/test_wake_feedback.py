"""Aaria Desk hands-free feedback (AD-14): while it waits for "Hey Aaria" the
person sees that it is listening and what it hears (audio/wake.py Feedback),
and hears a short tone when it wakes (audio/hear.py).

Most tests here need no model: the audio is synthetic and the scores come
from a stand-in detector, so they run wherever the brain does. The last ones
use the real model on the recorded clips and are skipped without ONNX Runtime.
"""

from __future__ import annotations

import array
import asyncio
import io
import math
import random
import subprocess
import sys
import types
from pathlib import Path

import pytest

from freefall.audio import hear, wake

RATE = wake.RATE
STEP = wake.FRAME * 2  # bytes in one 80 ms frame
FIX = Path(__file__).parent / "fixtures" / "wake"


def tone(seconds: float, amp: int, hz: float = 220.0) -> bytes:
    n = round(RATE * seconds)
    return array.array("h", (int(amp * math.sin(2 * math.pi * hz * i / RATE)) for i in range(n))).tobytes()


def hiss(seconds: float, amp: int, seed: int = 1) -> bytes:
    """Steady noise, like a room or a fan: every sample between -amp and amp."""
    rnd = random.Random(seed)
    return array.array("h", (rnd.randint(-amp, amp) for _ in range(round(RATE * seconds)))).tobytes()


def zeros(seconds: float) -> bytes:
    return b"\x00\x00" * round(RATE * seconds)


def mix(a: bytes, b: bytes) -> bytes:
    x, y = array.array("h"), array.array("h")
    x.frombytes(a)
    y.frombytes(b)
    return array.array("h", (max(-32768, min(32767, p + q)) for p, q in zip(x, y))).tobytes()


def scaled(pcm: bytes, k: float) -> bytes:
    x = array.array("h")
    x.frombytes(pcm)
    return array.array("h", (int(v * k) for v in x)).tobytes()


def frames(pcm: bytes) -> list[bytes]:
    return [pcm[i : i + STEP] for i in range(0, len(pcm) - STEP + 1, STEP)]


async def chunks_of(pcm: bytes, chunk_s: float = 0.03):
    step = int(RATE * chunk_s) * 2
    for i in range(0, len(pcm), step):
        yield pcm[i : i + step], RATE


class Scripted:
    """A stand-in for wake.Detector: the score of frame i is scores[i] (0.0
    when none is given), and it wakes like the real one, on two frames in a
    row at the threshold."""

    threshold = 0.84
    confirm_frames = 2

    def __init__(self):
        self.scores: dict[int, float] = {}
        self.score, self.run, self.seen = 0.0, 0, 0

    def at(self, frame: int, *scores: float) -> Scripted:
        for i, s in enumerate(scores):
            self.scores[frame + i] = s
        return self

    def detect(self, frame: bytes) -> bool:
        assert len(frame) == STEP
        self.score = self.scores.get(self.seen, 0.0)
        self.seen += 1
        self.run = self.run + 1 if self.score >= self.threshold else 0
        return self.run >= self.confirm_frames


def feedback(**kw) -> tuple[wake.Feedback, io.StringIO]:
    out = io.StringIO()
    kw.setdefault("confirm_frames", 2)
    return wake.Feedback(0.84, out, **kw), out


def shown(pcm: bytes, frame_scores: dict[int, float] | None = None, **kw) -> list[str]:
    """What the feedback writes for `pcm`, fed frame by frame, as lines."""
    fb, out = feedback(**kw)
    known = frame_scores or {}
    for i, f in enumerate(frames(pcm)):
        fb.frame(f, known.get(i, 0.0))
    return out.getvalue().splitlines()


def tries(*seconds: float, score: float = 0.5) -> dict[int, float]:
    """Scores for tries at "Hey Aaria" that begin at these times and do not
    wake it: `score` for four frames in a row each."""
    out = {}
    for t in seconds:
        for i in range(4):
            out[round(t / 0.08) + i] = score
    return out


STATUS = 'Listening... microphone: {}; "Hey Aaria" now {}, best {} (needs 0.84)'
MUTED = "Listening... microphone: no sound. Is it muted or switched off?"
ROOM = 30  # hiss this high is a quiet room: about -65 dBFS
FAINT = 60  # a tone this high is far too quiet to record: about -58 dBFS
VOICE = 8000  # and this is a voice at a good level: about -15 dBFS


def status(level: str, now: str = "0.00", best: str | None = None) -> str:
    return STATUS.format(level, now, now if best is None else best)


def bursts(seconds: float, amp: int, floor: bytes | None = None) -> bytes:
    """Someone speaking on and off: 0.6 s of sound, 1.4 s of pause, over a steady floor."""
    one = tone(0.6, amp) + zeros(1.4)
    pcm = (one * math.ceil(seconds / 2.0))[: round(RATE * seconds) * 2]
    return mix(pcm, floor if floor is not None else hiss(seconds, 3))


# ---------------------------------------------------------------- the status line


def test_the_level_in_a_word():
    assert wake.level_name(-120.0, heard=False) == "no sound"
    assert wake.level_name(-64.0) == "quiet"
    assert wake.level_name(-35.1) == "quiet" and wake.level_name(-35.0) == "OK"
    assert wake.level_name(-9.1) == "OK" and wake.level_name(-9.0) == "loud"
    assert wake.level_name(-20.0, clipped=True) == "loud"
    # "too quiet" is tied to the recorder that takes the request
    from freefall.audio.vad import EnergyVAD

    assert EnergyVAD().min_db < wake.TOO_QUIET_DBFS == EnergyVAD().min_db + 5 < wake.QUIET_DBFS < wake.LOUD_DBFS


def test_a_status_line_every_two_seconds_with_the_level_and_the_scores():
    """Through wait_for_wake, as `hear --wake` runs it: 2 s of quiet room,
    2 s of a voice, 2 s of something far too loud, 2 s of quiet room."""
    audio = hiss(2.0, ROOM) + tone(2.0, VOICE) + tone(2.0, 30000) + hiss(2.0, ROOM)
    detector = Scripted().at(30, 0.31, 0.35).at(60, 0.52, 0.52, 0.6)
    fb, out = feedback()
    with pytest.raises(EOFError):
        asyncio.run(wake.wait_for_wake(chunks_of(audio), detector, fb))
    assert out.getvalue().splitlines() == [
        status("quiet"),
        status("OK", "0.31"),
        status("loud", "0.52"),
        status("quiet", "0.00", best="0.52"),  # "now" is these 2 s only; "best" stays
    ]
    assert detector.seen == 100  # 8 s of 80 ms frames: a line every 25 frames, 2 s


def test_a_score_counts_once_it_is_kept_up_long_enough_to_wake():
    """Waking needs the score for two frames in a row. One frame alone above
    the threshold wakes nothing, so it must not read as "0.95 (needs 0.84)"."""
    fb, _ = feedback()
    for score in (0.0, 0.95, 0.0, 0.5, 0.9, 0.2):
        fb.frame(zeros(0.08), score)
    assert fb.best == 0.5
    fb, _ = feedback(confirm_frames=1)  # a detector that wakes on one frame
    for score in (0.0, 0.95, 0.0):
        fb.frame(zeros(0.08), score)
    assert fb.best == 0.95


def test_a_score_just_under_the_threshold_never_reads_as_the_threshold():
    assert shown(hiss(2.0, ROOM), {0: 0.8399, 1: 0.8399}) == [status("quiet", "0.83")]


def test_waking_shows_the_score_that_woke_it_and_the_level_of_the_last_two_seconds():
    # "Hey Aaria" at a good level, then its quiet tail: the wake comes in the tail.
    audio = hiss(2.0, ROOM) + tone(0.8, VOICE) + hiss(0.4, ROOM) + hiss(2.0, ROOM)
    detector = Scripted().at(35, 0.7, 0.9, 0.97)
    fb, out = feedback()

    async def go():
        await wake.wait_for_wake(chunks_of(audio), detector, fb)
        fb.finish()

    asyncio.run(go())
    assert detector.seen == 38, "it woke on the second frame at the threshold"
    assert out.getvalue().splitlines() == [status("quiet"), status("OK", "0.90")]
    assert fb.woke_too_quiet() is False


def test_sound_at_the_limit_reads_loud_even_for_a_moment():
    clipped = array.array("h")
    clipped.frombytes(tone(2.0, 3000))
    clipped[5000] = 32767
    assert shown(clipped.tobytes()) == [status("loud")]
    assert shown(tone(2.0, 3000)) == [status("OK")]


def test_a_microphone_that_sends_nothing_is_asked_about_after_ten_seconds():
    lines = shown(zeros(14.0))
    assert lines == [status("no sound")] * 4 + [MUTED] * 3
    # one sample that is not zero is a microphone that is on
    lines = shown(zeros(11.0) + b"\x01\x00" + zeros(3.0))
    assert lines == [status("no sound")] * 4 + [MUTED, status("quiet"), status("no sound")]


# ---------------------------------------------------------------- the quiet-microphone sentence


def test_two_half_heard_tries_at_a_very_quiet_level_get_the_plain_sentence_once():
    lines = shown(bursts(30.0, FAINT), tries(1.0, 5.0, 13.0, 17.0, 23.0))
    assert lines.count(wake.QUIET_MIC) == 1
    assert "very quiet" in wake.QUIET_MIC and "Windows Sound settings" in wake.QUIET_MIC
    at = lines.index(wake.QUIET_MIC)
    assert at == 4, "four status lines (8 s) before it, and it comes with the fifth (10 s)"
    assert lines[at + 1] == status("quiet", "0.00", best="0.50")
    assert len(lines) == 15 + 1


def test_a_silent_room_is_not_told_its_microphone_is_quiet():
    """Nobody is speaking: the status line says quiet and that is all."""
    assert shown(hiss(30.0, ROOM)) == [status("quiet")] * 15


def test_faint_sounds_that_are_not_tries_are_not_told_either():
    """A television next door, someone talking in another room, a fan, a hum,
    a click: Aaria hears faint sound, but nobody is trying to wake it."""
    for audio in (
        bursts(30.0, FAINT),  # a far-off voice, on and off
        mix(tone(20.0, FAINT), hiss(20.0, 3)),  # a steady hum
        hiss(5.0, 3) + hiss(15.0, 40, seed=2),  # a fan starting up
        mix((tone(0.08, FAINT) + zeros(1.92)) * 10, hiss(20.0, 3)),  # clicks
        (hiss(1.5, 3) + hiss(1.5, 60, seed=2)) * 7,  # an appliance switching on and off
        hiss(4.0, ROOM) + zeros(0.2) + hiss(4.0, ROOM) + zeros(0.2) + hiss(6.0, ROOM),  # the sound dropping out
    ):
        assert wake.QUIET_MIC not in shown(audio)
    # ordinary speech scores a little now and then (0.12 at most on the recorded clip): not a try
    assert wake.QUIET_MIC not in shown(bursts(30.0, FAINT), tries(1.0, 5.0, 9.0, 13.0, score=0.15))


def test_one_try_is_not_enough():
    assert wake.QUIET_MIC not in shown(bursts(30.0, FAINT), tries(3.0))
    # nor is one try that lasts across two status lines
    assert wake.QUIET_MIC not in shown(bursts(30.0, FAINT), {i: 0.5 for i in range(20, 30)})
    # nor are two tries more than ten seconds apart
    assert wake.QUIET_MIC not in shown(bursts(30.0, FAINT), tries(1.0, 14.0))


def test_tries_at_a_good_level_get_no_sentence():
    """The microphone is fine; something else keeps it from waking."""
    lines = shown(bursts(30.0, VOICE, hiss(30.0, ROOM)), tries(1.0, 5.0, 9.0, 13.0, 17.0))
    assert wake.QUIET_MIC not in lines and all("microphone: OK" in line for line in lines)
    # quiet, but loud enough for the recorder (about -37 dBFS): no sentence either
    lines = shown(bursts(30.0, 650), tries(1.0, 5.0, 9.0, 13.0, 17.0))
    assert wake.QUIET_MIC not in lines and all("microphone: quiet" in line for line in lines)


def test_a_good_level_in_between_holds_the_sentence_back():
    """Very quiet for 10 s means all of it: one loud enough moment and the count starts again."""
    audio = bursts(8.0, FAINT) + mix(tone(0.6, VOICE) + zeros(1.4), hiss(2.0, 3)) + bursts(8.0, FAINT)
    scores = tries(1.0, 5.0, 11.0, 15.0)
    assert wake.QUIET_MIC not in shown(audio, scores)
    assert wake.QUIET_MIC in shown(audio + bursts(4.0, FAINT), scores)


# ---------------------------------------------------------------- --scores


def test_scores_prints_every_score_above_the_floor_and_how_loud_it_was_heard():
    audio = hiss(1.0, ROOM) + tone(1.0, VOICE)
    lines = shown(audio, {5: 0.05, 6: 0.051, 14: 0.31, 15: 0.9, 16: 0.2}, scores=True)

    def db(text: str) -> float:
        number = text.rsplit(" ", 2)[1]
        assert text.endswith(f" {number} dB")
        return float(number)

    assert lines[:2] == [
        "Each score is for about the 2 s of sound before it, heard at the level beside it.",
        "0 dB is the loudest a microphone can send. Aaria wakes when 2 scores in a row reach 0.84.",
    ]
    lines = lines[2:]
    # 0.051 is above 0.05 and printed; 0.05 itself is not. One score of 0.90 is printed as it is.
    assert [line.rsplit(" ", 2)[0] for line in lines[:4]] == [
        "  score 0.05, heard at",
        "  score 0.31, heard at",
        "  score 0.90, heard at",
        "  score 0.20, heard at",
    ]
    assert db(lines[0]) == pytest.approx(-65, abs=1.5), "only the quiet room so far"
    assert db(lines[1]) == db(lines[2]) == db(lines[3]) == pytest.approx(-15, abs=1.0), "the voice"
    summary, numbers = lines[4].split("; loudest ")
    loudest, quietest = numbers.split(", quietest ")
    # "best" is what was kept up for two frames in a row: 0.31, then 0.20 (not the single 0.90)
    assert summary == status("OK", "0.31") and len(lines) == 5
    assert db("x " + loudest) == pytest.approx(-15, abs=1.0) and db("x " + quietest) == pytest.approx(-65, abs=1.5)


def test_without_scores_only_the_status_line_is_shown():
    assert shown(hiss(2.0, ROOM), {i: 0.3 for i in range(25)}) == [status("quiet", "0.30")]


# ---------------------------------------------------------------- a console window


def test_in_a_console_window_the_status_line_is_drawn_again_in_place():
    fb, out = feedback(inplace=True)
    for f in frames(hiss(4.0, ROOM) + tone(2.0, VOICE)):
        fb.frame(f, 0.0)
    text = out.getvalue()
    assert "\n" not in text, "nothing scrolls while it waits"
    drawn = text.split("\r")[1:]
    assert [d.rstrip() for d in drawn] == [
        'Listening.   microphone: quiet; "Hey Aaria" now 0.00, best 0.00 (needs 0.84)',
        'Listening..  microphone: quiet; "Hey Aaria" now 0.00, best 0.00 (needs 0.84)',
        'Listening... microphone: OK; "Hey Aaria" now 0.00, best 0.00 (needs 0.84)',
    ]
    # a shorter line is padded to cover the longer one it replaces
    assert len(drawn[2]) == len(drawn[1])
    fb.finish()
    assert out.getvalue().endswith("\n") and out.getvalue().count("\n") == 1


def test_every_status_line_fits_an_80_column_window():
    fb, out = feedback(inplace=True)
    for f in frames(zeros(14.0)):  # "no sound" is the longest level word, three dots the longest prefix
        fb.frame(f, 0.0)
    drawn = out.getvalue().split("\r")
    assert max(len(d) for d in drawn) == 79
    assert drawn[3] == 'Listening... microphone: no sound; "Hey Aaria" now 0.00, best 0.00 (needs 0.84)'


def test_the_sentence_gets_lines_of_its_own_above_the_status_line():
    fb, out = feedback(inplace=True)
    for i, f in enumerate(frames(bursts(12.0, FAINT))):
        fb.frame(f, tries(1.0, 5.0).get(i, 0.0))
    fb.finish()
    text = out.getvalue()
    lines = text.split("\n")
    # the status line on screen is wiped, the sentence is written (broken between
    # words, an 80-column window would break it inside one), the status is drawn below it
    wiped = lines[0].split("\r")
    assert wiped[-2].strip() == "" and len(wiped[-2]) == len(wiped[-3])
    assert " ".join([wiped[-1], lines[1]]) == wake.QUIET_MIC
    assert max(len(wiped[-1]), len(lines[1])) <= 79
    assert lines[2].split("\r")[-1].startswith("Listening")
    assert text.count("very quiet") == 1


def test_scores_scroll_even_in_a_console_window():
    fb, out = feedback(inplace=True, scores=True)
    for f in frames(hiss(2.0, ROOM)):
        fb.frame(f, 0.2)
    assert "\r" not in out.getvalue() and out.getvalue().count("\n") == 2 + 25 + 1


def test_a_window_that_cannot_be_written_to_does_not_stop_the_listening():
    class Gone(io.StringIO):
        def write(self, s):
            raise OSError("the window is gone")

    detector = Scripted().at(40, 0.9, 0.9)
    fb = wake.Feedback(0.84, Gone(), confirm_frames=2)
    asyncio.run(wake.wait_for_wake(chunks_of(hiss(5.0, ROOM)), detector, fb))
    fb.finish()
    assert detector.seen == 42


def test_without_feedback_waiting_is_as_before():
    detector = Scripted().at(10, 0.9, 0.9)
    asyncio.run(wake.wait_for_wake(chunks_of(hiss(2.0, ROOM)), detector))
    assert detector.seen == 12


# ---------------------------------------------------------------- the tone, and `hear --wake` as a whole


class FakeWinsound:
    def __init__(self, fail: bool = False):
        self.calls, self.fail = [], fail

    def Beep(self, hz, ms):
        self.calls.append((hz, ms))
        if self.fail:
            raise RuntimeError("Failed to beep")


def on_windows(monkeypatch, winsound) -> None:
    """Windows, as far as wake_beep can tell, with `winsound` as its sound module."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "winsound", winsound)
    monkeypatch.delenv("AARIA_BEEP", raising=False)


def test_the_tone_is_short_and_plays_through_winsound(monkeypatch):
    fake = FakeWinsound()
    on_windows(monkeypatch, fake)
    assert hear.wake_beep() is True
    assert fake.calls == [(hear.BEEP_HZ, hear.BEEP_MS)] and hear.BEEP_MS <= 200


@pytest.mark.parametrize("value", ["off", "Off", " OFF ", "0", "no", "false"])
def test_the_tone_can_be_turned_off(monkeypatch, value):
    fake = FakeWinsound()
    on_windows(monkeypatch, fake)
    monkeypatch.setenv("AARIA_BEEP", value)
    assert hear.wake_beep() is False and fake.calls == []


def test_no_tone_is_not_an_error(monkeypatch):
    on_windows(monkeypatch, FakeWinsound(fail=True))  # no sound device
    assert hear.wake_beep() is False
    on_windows(monkeypatch, None)  # a Python without winsound: the import fails
    assert hear.wake_beep() is False


def test_the_tone_is_for_windows_only(monkeypatch):
    fake = FakeWinsound()
    on_windows(monkeypatch, fake)
    monkeypatch.setattr(sys, "platform", "linux")
    assert hear.wake_beep() is False and fake.calls == []


def test_skipping_audio_drops_that_much_and_no_more():
    async def go():
        stream = chunks_of(tone(0.3, 20000) + tone(0.3, 1000))
        await hear.skip_audio(stream, 0.3)
        return b"".join([pcm async for pcm, _ in stream])

    rest = array.array("h")
    rest.frombytes(asyncio.run(go()))
    assert len(rest) == round(RATE * 0.3) and max(rest) <= 1000


def wake_run(monkeypatch, capsys, *, beeps: bool, scores: bool = False, hey: int = VOICE):
    """`freefall hear --wake` on a made-up microphone: a quiet room, "Hey
    Aaria" (as loud as `hey`), then (as the microphone hears it) the tone from
    the speakers, a pause and the request. Returns (exit code, stdout, stderr,
    the audio that was sent to speech-to-text)."""
    from freefall.audio import local_speech, sources, stt

    heard_back = tone(0.24, 20000) + zeros(0.4)
    said = mix(tone(0.48, hey), hiss(0.48, ROOM, seed=3))
    audio = hiss(2.4, ROOM) + said + heard_back + tone(1.0, VOICE) + zeros(1.3)
    detector = Scripted().at(31, 0.2, 0.5, 0.7, 0.86, 0.9)  # wakes on frame 35, where the voice ends
    sent = []

    class FakeSTT:
        async def transcribe(self, pcm, rate):
            sent.append(pcm)
            return "open edprosys"

    def beep():
        print("<the tone>", file=sys.stderr, flush=True)
        return beeps

    monkeypatch.setattr(local_speech, "problem", lambda spec: None)
    monkeypatch.setattr(sources, "mic_chunks", lambda: chunks_of(audio))
    monkeypatch.setattr(stt, "make_stt", lambda spec, cfg: FakeSTT())
    monkeypatch.setattr(wake, "Detector", lambda: detector)
    monkeypatch.setattr(hear, "wake_beep", beep)
    args = types.SimpleNamespace(stt="", language="", wait=8.0, max_seconds=15.0, wake=True, scores=scores)
    code = hear.run(args)
    out = capsys.readouterr()
    return code, out.out, out.err, b"".join(sent)


def test_hear_wake_shows_what_it_hears_then_the_tone_then_listens(monkeypatch, capsys):
    code, out, err, sent = wake_run(monkeypatch, capsys, beeps=True)
    assert code == 0 and out == "open edprosys\n", "stdout is still only the words"
    assert err.splitlines() == [
        'Say "Hey Aaria"...',
        status("quiet"),
        status("OK", "0.86"),
        "<the tone>",
        "Yes? Listening.",
    ]
    samples = array.array("h")
    samples.frombytes(sent)
    assert max(samples) <= VOICE, "the tone heard back through the microphone is not part of the request"
    assert 1.0 <= len(samples) / RATE < 2.6


def test_a_hey_aaria_too_quiet_for_the_request_is_told_at_once(monkeypatch, capsys):
    """The wake word hears a very quiet voice; the recorder that takes the
    request does not. Say so with "Yes? Listening.", not after a failed request."""
    code, out, err, _ = wake_run(monkeypatch, capsys, beeps=True, hey=FAINT)
    assert code == 0 and out == "open edprosys\n"
    assert err.splitlines() == [
        'Say "Hey Aaria"...',
        status("quiet"),
        status("quiet", "0.86"),
        "<the tone>",
        "Yes? Listening.",
        wake.QUIET_MIC,
    ]
    # about -41 dBFS: the recorder would keep only part of a request (measured: 3.2 s of 4.0 s)
    assert wake.QUIET_MIC in wake_run(monkeypatch, capsys, beeps=True, hey=400)[2]
    # about -37 dBFS reads quiet, and the recorder still takes it: no sentence
    err = wake_run(monkeypatch, capsys, beeps=True, hey=650)[2]
    assert status("quiet", "0.86") in err and wake.QUIET_MIC not in err


def test_the_quiet_microphone_is_said_once_not_again_when_it_wakes():
    fb, out = feedback()
    for i, f in enumerate(frames(bursts(13.0, FAINT))):  # the sentence comes at 10 s
        fb.frame(f, tries(1.0, 5.0).get(i, 0.0))
    fb.finish()
    assert fb.hinted and out.getvalue().count(wake.QUIET_MIC) == 1
    assert fb.woke_too_quiet() is False
    fb, _ = feedback()
    for f in frames(hiss(1.0, ROOM) + tone(0.6, FAINT)):
        fb.frame(f, 0.0)
    fb.finish()
    assert fb.woke_too_quiet() is True and fb.woke_too_quiet() is False
    fb, _ = feedback()
    fb.finish()  # nothing heard at all: nothing to say
    assert fb.woke_too_quiet() is False


def test_nothing_heard_no_longer_says_press_enter():
    """Since AD-13 the launcher listens again by itself; hands-free waits for the next "Hey Aaria"."""
    assert "Enter" not in hear.NOT_HEARD
    with pytest.raises(hear.NothingHeard, match="^I did not hear anything.$"):
        asyncio.run(hear.record_utterance(chunks_of(zeros(2.0)), wait_s=1.0))


def test_without_a_tone_nothing_is_dropped(monkeypatch, capsys):
    """No tone played (not Windows, or turned off): what follows "Hey Aaria" is all kept."""
    code, out, _, sent = wake_run(monkeypatch, capsys, beeps=False)
    assert code == 0 and out == "open edprosys\n"
    samples = array.array("h")
    samples.frombytes(sent)
    assert max(samples) > 15000


def test_hear_wake_scores_prints_each_score(monkeypatch, capsys):
    _, _, err, _ = wake_run(monkeypatch, capsys, beeps=True, scores=True)
    lines = err.splitlines()
    assert lines[1].startswith("Each score is for about the 2 s of sound before it")
    assert lines[2].endswith("Aaria wakes when 2 scores in a row reach 0.84.")
    assert [line.split(",")[0] for line in lines if line.startswith("  score")] == [
        "  score 0.20",
        "  score 0.50",
        "  score 0.70",
        "  score 0.86",
        "  score 0.90",
    ]
    assert lines[-1] == "Yes? Listening." and "; loudest -15 dB, quietest " in lines[-3]


def dead_microphone_run(monkeypatch, capsys, mic, wait: float) -> tuple[int, list[str]]:
    from freefall.audio import local_speech, sources, stt

    monkeypatch.setattr(hear, "GAP_S", 0.05)
    monkeypatch.setattr(local_speech, "problem", lambda spec: None)
    monkeypatch.setattr(sources, "mic_chunks", mic)
    monkeypatch.setattr(stt, "make_stt", lambda spec, cfg: None)
    monkeypatch.setattr(wake, "Detector", Scripted)
    args = types.SimpleNamespace(stt="", language="", wait=wait, max_seconds=15.0, wake=True, scores=False)
    return hear.run(args), capsys.readouterr().err.splitlines()


def test_hands_free_gives_up_when_the_microphone_sends_nothing_at_all(monkeypatch, capsys):
    """Blocked, unplugged, or the laptop woke from sleep: say so and stop, so
    the launcher starts listening afresh, instead of a window that waits forever."""

    async def dead():
        await asyncio.sleep(3600)
        yield b"", RATE

    code, err = dead_microphone_run(monkeypatch, capsys, dead, wait=0.05)
    assert code == 2 and err == ['Say "Hey Aaria"...', hear.MIC_SILENT]


def test_hands_free_gives_up_when_the_microphone_stops_part_way(monkeypatch, capsys):
    async def stalls():
        async for chunk in chunks_of(hiss(2.4, ROOM)):
            yield chunk
        await asyncio.sleep(3600)

    code, err = dead_microphone_run(monkeypatch, capsys, stalls, wait=8.0)
    assert code == 2 and err == ['Say "Hey Aaria"...', status("quiet"), status("quiet"), hear.MIC_SILENT]


def test_scores_is_a_cli_flag():
    from freefall import cli

    ns = cli.build_parser().parse_args(["hear", "--wake", "--scores"])
    assert ns.func is cli.cmd_hear and ns.wake and ns.scores
    assert cli.build_parser().parse_args(["hear", "--wake"]).scores is False


def test_the_launcher_says_what_to_do_and_what_the_line_means():
    start = (Path(__file__).parents[1] / "clients/windows/packaging/freefall.cmd").read_text(encoding="ascii")
    wake_part = start[start.index(":wake\n") :]
    assert 'echo Hands-free: say "Hey Aaria", wait for the beep, then say your task.' in wake_part
    assert 'echo The line below shows what Aaria hears ("quiet" until you speak).' in wake_part


# ---------------------------------------------------------------- Telugu and Hindi words reach the launcher

TELUGU = "ఎడ్‌ప్రోసిస్ తెరువు"
HINDI = "मेरे पीआर खोलो"


def test_the_words_are_written_as_utf8_whatever_the_code_page(monkeypatch):
    """The Windows launcher sends the words to a file (cp1252 there) and reads it back as UTF-8."""
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252", newline="\n"))
    hear.print_words(TELUGU)
    hear.print_words(HINDI)
    assert raw.getvalue().decode("utf-8") == f"{TELUGU}\n{HINDI}\n"


def dash_i(code: str, out: Path) -> subprocess.CompletedProcess:
    """Run `code` the way the Windows launcher runs Python: `python -I ... > file`.
    -I ignores PYTHONIOENCODING, so Python picks the file's encoding itself."""
    with open(out, "wb") as f:
        return subprocess.run([sys.executable, "-I", "-c", code], stdout=f, stderr=subprocess.PIPE, timeout=120)


def test_telugu_words_reach_a_file_the_way_the_launcher_runs_python(tmp_path):
    src = str(Path(hear.__file__).resolve().parents[2])
    code = (
        f"import sys; sys.path.insert(0, {src!r}); from freefall.audio import hear; hear.print_words({ascii(TELUGU)})"
    )
    done = dash_i(code, tmp_path / "words.txt")
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert (tmp_path / "words.txt").read_bytes().decode("utf-8").splitlines() == [TELUGU]


def test_on_windows_a_plain_print_of_telugu_to_that_file_stops_with_an_error(tmp_path):
    """Why print_words exists. On Windows, Python writes a file in the
    computer's code page (cp1252 on most), which has no Telugu or Hindi
    letters: a plain print of the words ended the program with an error, and
    the launcher got nothing."""
    if sys.platform != "win32":
        pytest.skip("only Windows writes files in a code page; elsewhere it is UTF-8 already")
    done = dash_i("import sys; sys.stderr.write(f'{sys.stdout.encoding} {sys.flags.utf8_mode}')", tmp_path / "a.txt")
    picked, utf8_mode = done.stderr.decode("ascii").split()
    if utf8_mode != "0":
        pytest.skip("this Python writes UTF-8 everywhere (UTF-8 mode)")
    with pytest.raises(UnicodeEncodeError):
        TELUGU.encode(picked)
    done = dash_i(f"print({ascii(TELUGU)})", tmp_path / "plain.txt")
    assert done.returncode != 0 and b"UnicodeEncodeError" in done.stderr, picked


# ---------------------------------------------------------------- the real model on the recorded clips


def real_detector():
    pytest.importorskip("onnxruntime")
    pytest.importorskip("numpy")
    return wake.Detector()


def noisy(pcm: bytes, rms: float, seed: int) -> bytes:
    """`pcm` with steady hiss of that strength under it (needs numpy, like the real model)."""
    import numpy as np

    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float64)
    x = x + np.random.default_rng(seed).normal(0, rms, len(x))
    return np.clip(np.round(x), -32768, 32767).astype(np.int16).tobytes()


def test_the_real_detector_keeps_its_newest_score():
    from freefall.audio.sources import read_wav

    det = real_detector()
    pcm, _ = read_wav(FIX / "hey_aaria_heldout_voice.wav")
    assert det.score == 0.0
    scores = []
    for f in frames(zeros(1.0) + pcm):
        assert det.process(f) == det.score
        scores.append(det.score)
    assert max(scores) > det.threshold
    det.reset()
    assert det.score == 0.0


def test_a_recorded_hey_aaria_shows_a_good_level_and_the_score_that_woke_it():
    from freefall.audio.sources import read_wav

    det = real_detector()
    pcm, _ = read_wav(FIX / "hey_aaria_heldout_voice.wav")
    fb, out = feedback(confirm_frames=det.confirm_frames)
    fb.threshold = det.threshold

    async def go():
        await wake.wait_for_wake(chunks_of(mix(hiss(8.0, ROOM), zeros(4.0) + pcm + zeros(8.0))), det, fb)
        fb.finish()

    asyncio.run(go())
    lines = out.getvalue().splitlines()
    assert lines[:2] == [status("quiet")] * 2
    last = lines[-1]
    assert last.startswith('Listening... microphone: OK; "Hey Aaria" now ') and last.endswith(" (needs 0.84)")
    assert float(last.split("best ")[1].split(" ")[0]) >= 0.84
    assert fb.woke_too_quiet() is False


def test_recorded_speech_that_is_not_hey_aaria_stays_far_from_waking():
    from freefall.audio.sources import read_wav

    det = real_detector()
    pcm, _ = read_wav(FIX / "not_wake_speech.wav")
    fb, out = feedback(confirm_frames=det.confirm_frames)
    with pytest.raises(EOFError):
        asyncio.run(wake.wait_for_wake(chunks_of(mix(hiss(8.0, ROOM), zeros(1.0) + pcm + zeros(8.0))), det, fb))
    lines = out.getvalue().splitlines()
    assert len(lines) == 4 and all(line.startswith("Listening... microphone: ") for line in lines)
    assert "microphone: OK" in lines[1] and fb.best < wake.NEAR_SCORE


def test_recorded_speech_played_very_quietly_is_not_taken_for_tries():
    """A far-off voice that is not "Hey Aaria", for 14 s: quiet, and no sentence."""
    from freefall.audio.sources import read_wav

    det = real_detector()
    pcm, _ = read_wav(FIX / "not_wake_speech.wav")
    faint = scaled(pcm, 0.012) * 3
    fb, out = feedback(confirm_frames=det.confirm_frames)
    with pytest.raises(EOFError):
        asyncio.run(wake.wait_for_wake(chunks_of(mix(hiss(14.0, 3), faint)), det, fb))
    lines = out.getvalue().splitlines()
    assert len(lines) == 7 and all("microphone: quiet" in line for line in lines)


def test_a_recorded_hey_aaria_too_faint_under_noise_gets_the_sentence():
    """The recorded "Hey Aaria" three times at about -44 dBFS, with hiss only
    3 dB under it: the real model half-hears it (0.30, 0.60 and 0.27 with
    this hiss) and does not wake."""
    from freefall.audio.sources import read_wav

    det = real_detector()
    pcm, _ = read_wav(FIX / "hey_aaria_heldout_voice.wav")
    one = scaled(pcm, 0.0447) + zeros(0.5)
    audio = noisy(zeros(1.0) + one * 3 + zeros(2.0), 140, seed=1)
    fb, out = feedback(confirm_frames=det.confirm_frames)
    with pytest.raises(EOFError):
        asyncio.run(wake.wait_for_wake(chunks_of(audio), det, fb))
    lines = out.getvalue().splitlines()
    assert lines.count(wake.QUIET_MIC) == 1 and wake.NEAR_SCORE <= fb.best < det.threshold
    assert all("microphone: quiet" in line for line in lines if line != wake.QUIET_MIC)
