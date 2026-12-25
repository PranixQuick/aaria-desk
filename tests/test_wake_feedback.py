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
    when the list is over), and it wakes like the real one, on two frames in a
    row at the threshold."""

    threshold = 0.84
    confirm_frames = 2

    def __init__(self, scores=()):
        self.scores, self.score, self.run, self.seen = dict(enumerate(scores)), 0.0, 0, 0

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
    return wake.Feedback(0.84, out, **kw), out


def shown(pcm: bytes, frame_scores=(), **kw) -> list[str]:
    """What the feedback writes for `pcm`, fed frame by frame, as lines."""
    fb, out = feedback(**kw)
    known = dict(enumerate(frame_scores))
    for i, f in enumerate(frames(pcm)):
        fb.frame(f, known.get(i, 0.0))
    return out.getvalue().splitlines()


STATUS = 'Listening... microphone: {}; best "Hey Aaria" so far: {} (needs 0.84)'
ROOM = 30  # hiss this high is a quiet room: about -65 dBFS
FAINT = 60  # a tone this high is far too quiet for speech: about -58 dBFS
VOICE = 8000  # and this is a voice at a good level: about -15 dBFS


def bursts(seconds: float, amp: int, floor: bytes | None = None) -> bytes:
    """Something like a person trying again and again: 0.6 s of sound, 1.4 s
    of pause, over a steady floor."""
    one = tone(0.6, amp) + zeros(1.4)
    pcm = (one * math.ceil(seconds / 2.0))[: round(RATE * seconds) * 2]
    return mix(pcm, floor if floor is not None else hiss(seconds, 3))


# ---------------------------------------------------------------- the level, in a word


def test_the_level_in_a_word():
    assert wake.level_name(-120.0, heard=False) == "no sound"
    assert wake.level_name(-64.0) == "quiet"
    assert wake.level_name(-35.1) == "quiet" and wake.level_name(-35.0) == "OK"
    assert wake.level_name(-9.1) == "OK" and wake.level_name(-9.0) == "loud"
    # what the recorder takes for speech at all, kept in step with it
    from freefall.audio.vad import EnergyVAD

    assert wake.TOO_QUIET_DBFS == EnergyVAD().min_db < wake.QUIET_DBFS < wake.LOUD_DBFS


def test_a_status_line_every_two_seconds_with_the_level_and_the_best_score():
    """Through wait_for_wake, as `hear --wake` runs it: 2 s of quiet room,
    2 s of a voice, 2 s of something far too loud."""
    audio = hiss(2.0, ROOM) + tone(2.0, VOICE) + tone(2.0, 30000)
    detector = Scripted().at(30, 0.31, 0.35).at(60, 0.52, 0.52, 0.6)
    fb, out = feedback(confirm_frames=detector.confirm_frames)
    with pytest.raises(EOFError):
        asyncio.run(wake.wait_for_wake(chunks_of(audio), detector, fb))
    assert out.getvalue().splitlines() == [
        STATUS.format("quiet", "0.00"),
        STATUS.format("OK", "0.31"),
        STATUS.format("loud", "0.52"),
    ]
    assert detector.seen == 75  # 6 s of 80 ms frames: a line every 25 frames, 2 s


def test_the_best_score_is_the_one_kept_up_long_enough_to_wake():
    """Waking needs the score for two frames in a row. One frame alone above
    the threshold wakes nothing, so it must not read as "0.95 (needs 0.84)"."""
    fb, _ = feedback(confirm_frames=2)
    for score in (0.0, 0.95, 0.0, 0.5, 0.9, 0.2):
        fb.frame(zeros(0.08), score)
    assert fb.best == 0.5
    fb, _ = feedback()  # a detector that wakes on one frame
    for score in (0.0, 0.95, 0.0):
        fb.frame(zeros(0.08), score)
    assert fb.best == 0.95


def test_a_score_just_under_the_threshold_never_reads_as_the_threshold():
    lines = shown(hiss(2.0, ROOM), [0.8399, 0.8399])
    assert lines == [STATUS.format("quiet", "0.83")]


def test_waking_shows_the_score_that_woke_it_and_the_level_of_the_last_two_seconds():
    # "Hey Aaria" at a good level, then its quiet tail: the wake comes in the tail.
    audio = hiss(2.0, ROOM) + tone(0.8, VOICE) + hiss(0.4, ROOM) + hiss(2.0, ROOM)
    detector = Scripted().at(35, 0.7, 0.9, 0.97)
    fb, out = feedback(confirm_frames=2)

    async def go():
        stream = chunks_of(audio)
        await wake.wait_for_wake(stream, detector, fb)
        fb.finish()

    asyncio.run(go())
    assert detector.seen == 38, "it woke on the second frame at the threshold"
    assert out.getvalue().splitlines() == [STATUS.format("quiet", "0.00"), STATUS.format("OK", "0.90")]


# ---------------------------------------------------------------- the quiet-microphone hint


def test_very_quiet_speech_gets_the_plain_hint_once_after_ten_seconds():
    lines = shown(bursts(30.0, FAINT))
    assert lines.count(wake.QUIET_MIC) == 1
    assert "very quiet" in wake.QUIET_MIC and "Windows Sound settings" in wake.QUIET_MIC
    at = lines.index(wake.QUIET_MIC)
    assert at == 4, "four status lines (8 s) before it, and it comes with the fifth (10 s)"
    assert lines[at + 1] == STATUS.format("quiet", "0.00")
    assert len(lines) == 15 + 1


def test_a_silent_room_is_not_told_its_microphone_is_quiet():
    """Nobody is speaking: the status line says quiet and that is all."""
    lines = shown(hiss(30.0, ROOM))
    assert lines == [STATUS.format("quiet", "0.00")] * 15


def test_a_muted_microphone_reads_no_sound():
    lines = shown(zeros(12.0))
    assert lines == [STATUS.format("no sound", "0.00")] * 6
    # one sample that is not zero is a microphone that is on
    assert shown(zeros(1.0) + b"\x01\x00" + zeros(1.0))[0] == STATUS.format("quiet", "0.00")


def test_speech_at_a_good_level_gets_no_hint():
    lines = shown(bursts(20.0, VOICE, hiss(20.0, ROOM)))
    assert wake.QUIET_MIC not in lines
    assert lines == [STATUS.format("OK", "0.00")] * 10


def test_soft_speech_the_recorder_can_still_use_reads_quiet_without_the_hint():
    lines = shown(bursts(20.0, 400))  # about -41 dBFS: under "OK", over the recorder's floor
    assert lines == [STATUS.format("quiet", "0.00")] * 10


def test_one_faint_noise_is_not_enough_for_the_hint():
    audio = mix(zeros(4.0) + tone(0.6, FAINT) + zeros(15.4), hiss(20.0, 3))
    assert wake.QUIET_MIC not in shown(audio)


def test_a_steady_hum_clicks_and_typing_are_not_someone_speaking():
    hum = mix(tone(20.0, FAINT), hiss(20.0, 3))
    assert wake.QUIET_MIC not in shown(hum)
    click = tone(0.08, FAINT) + zeros(1.92)
    assert wake.QUIET_MIC not in shown(mix(click * 10, hiss(20.0, 3)))
    # keys pressed six times a second, each much shorter than a frame
    typing = (tone(0.02, 400) + zeros(0.14)) * 125
    assert wake.QUIET_MIC not in shown(mix(typing, hiss(20.0, 3)))


def test_a_sound_is_a_syllable_long_and_clearly_above_the_rest():
    quiet, up = -70.0, -58.0
    assert wake.has_sound([quiet] * 10 + [up] * 3 + [quiet] * 12)
    assert not wake.has_sound([quiet, up, quiet, up, quiet, up] * 4), "three frames, but never in a row"
    assert not wake.has_sound([quiet] * 10 + [quiet + 9.0] * 5 + [quiet] * 10), "not clearly above"
    assert not wake.has_sound([up] * 25), "level all the way through: a hum"
    assert not wake.has_sound([-120.0] * 22 + [-85.0] * 3), "a flicker in a muted microphone"


def test_a_fan_that_starts_up_is_not_someone_speaking():
    """The room gets louder once and stays there."""
    audio = hiss(5.0, 3) + hiss(15.0, 40, seed=2)
    assert wake.QUIET_MIC not in shown(audio)


def test_a_good_level_in_between_holds_the_hint_back():
    """Very quiet for 10 s means all of it: one loud enough moment and the count starts again."""
    audio = bursts(8.0, FAINT) + mix(tone(0.6, VOICE) + zeros(1.4), hiss(2.0, 3)) + bursts(8.0, FAINT)
    assert wake.QUIET_MIC not in shown(audio)
    assert wake.QUIET_MIC in shown(audio + bursts(4.0, FAINT))


# ---------------------------------------------------------------- --scores


def test_scores_prints_every_score_above_the_floor_with_the_level_in_numbers():
    audio = hiss(1.0, ROOM) + tone(1.0, VOICE)
    scores = {5: 0.05, 6: 0.051, 14: 0.31, 15: 0.9}
    lines = shown(audio, [scores.get(i, 0.0) for i in range(25)], scores=True, confirm_frames=2)

    def db(text: str) -> float:
        number = text.rsplit(" ", 2)[1]
        assert text.endswith(f" {number} dB")
        return float(number)

    # 0.051 is above 0.05 and printed; 0.05 itself is not
    assert [line.rsplit(" ", 2)[0] for line in lines[:3]] == [
        "  score 0.05 (needs 0.84), microphone",
        "  score 0.31 (needs 0.84), microphone",
        "  score 0.90 (needs 0.84), microphone",
    ]
    assert db(lines[0]) == pytest.approx(-65, abs=1.5), "the quiet room"
    assert db(lines[1]) == db(lines[2]) == pytest.approx(-15, abs=1.0), "the voice"
    status, loudest, quietest = lines[3].split("; loudest ")[0], *lines[3].split("; loudest ")[1].split(", quietest ")
    assert status == STATUS.format("OK", "0.31") and len(lines) == 4
    assert db("x " + loudest) == pytest.approx(-15, abs=1.0) and db("x " + quietest) == pytest.approx(-65, abs=1.5)


def test_without_scores_only_the_status_line_is_shown():
    lines = shown(hiss(2.0, ROOM), [0.3] * 25)
    assert lines == [STATUS.format("quiet", "0.30")]


# ---------------------------------------------------------------- a console window


def test_in_a_console_window_the_status_line_is_drawn_again_in_place():
    fb, out = feedback(inplace=True)
    for f in frames(hiss(4.0, ROOM) + tone(2.0, VOICE)):
        fb.frame(f, 0.0)
    text = out.getvalue()
    assert "\n" not in text, "nothing scrolls while it waits"
    drawn = text.split("\r")[1:]
    assert [d.rstrip() for d in drawn] == [
        'Listening.   microphone: quiet; best "Hey Aaria" so far: 0.00 (needs 0.84)',
        'Listening..  microphone: quiet; best "Hey Aaria" so far: 0.00 (needs 0.84)',
        'Listening... microphone: OK; best "Hey Aaria" so far: 0.00 (needs 0.84)',
    ]
    # a shorter line is padded to cover the longer one it replaces
    assert len(drawn[2]) == len(drawn[1])
    fb.finish()
    assert out.getvalue().endswith("\n") and out.getvalue().count("\n") == 1


def test_the_longest_status_line_fits_an_80_column_window():
    fb, out = feedback(inplace=True)
    for f in frames(zeros(6.0)):  # "no sound" is the longest level word, three dots the longest prefix
        fb.frame(f, 0.0)
    assert max(len(d) for d in out.getvalue().split("\r")) <= 79


def test_the_hint_gets_a_line_of_its_own_above_the_status_line():
    fb, out = feedback(inplace=True)
    for f in frames(bursts(12.0, FAINT)):
        fb.frame(f, 0.0)
    fb.finish()
    lines = out.getvalue().split("\n")
    # the status line on screen is wiped, the hint is written, the status is drawn below it
    assert lines[0].endswith("\r" + wake.QUIET_MIC)
    before = lines[0][: -len(wake.QUIET_MIC)].split("\r")
    assert before[-2].strip() == "" and len(before[-2]) == len(before[-3])
    assert lines[1].split("\r")[-1].startswith("Listening")
    assert out.getvalue().count(wake.QUIET_MIC) == 1


def test_scores_scroll_even_in_a_console_window():
    fb, out = feedback(inplace=True, scores=True)
    for f in frames(hiss(2.0, ROOM)):
        fb.frame(f, 0.2)
    assert "\r" not in out.getvalue() and out.getvalue().count("\n") == 26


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


def test_the_tone_can_be_turned_off(monkeypatch):
    fake = FakeWinsound()
    on_windows(monkeypatch, fake)
    monkeypatch.setenv("AARIA_BEEP", "Off")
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
        STATUS.format("quiet", "0.00"),
        STATUS.format("OK", "0.86"),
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
        STATUS.format("quiet", "0.00"),
        STATUS.format("quiet", "0.86"),
        "<the tone>",
        "Yes? Listening.",
        wake.QUIET_MIC,
    ]


def test_the_quiet_microphone_is_said_once_not_again_when_it_wakes():
    fb, out = feedback(confirm_frames=2)
    for f in frames(bursts(13.0, FAINT)):  # the hint comes at 10 s
        fb.frame(f, 0.0)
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
    assert [line.split(" (")[0] for line in lines if line.startswith("  score")] == [
        "  score 0.20",
        "  score 0.50",
        "  score 0.70",
        "  score 0.86",
        "  score 0.90",
    ]
    assert lines[-1] == "Yes? Listening." and "; loudest -15 dB, quietest " in lines[-3]


def test_scores_is_a_cli_flag():
    from freefall import cli

    ns = cli.build_parser().parse_args(["hear", "--wake", "--scores"])
    assert ns.func is cli.cmd_hear and ns.wake and ns.scores
    assert cli.build_parser().parse_args(["hear", "--wake"]).scores is False


def test_the_launcher_tells_the_person_to_wait_for_the_tone():
    start = (Path(__file__).parents[1] / "clients/windows/packaging/freefall.cmd").read_text(encoding="ascii")
    wake_part = start[start.index(":wake\n") :]
    assert 'echo Hands-free: say "Hey Aaria", wait for the beep, then say your task.' in wake_part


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
    assert lines[:2] == [STATUS.format("quiet", "0.00")] * 2
    last = lines[-1]
    assert last.startswith("Listening... microphone: OK; best ") and last.endswith(" (needs 0.84)")
    assert float(last.split("so far: ")[1].split(" ")[0]) >= 0.84


def test_recorded_speech_that_is_not_hey_aaria_stays_far_from_waking():
    from freefall.audio.sources import read_wav

    det = real_detector()
    pcm, _ = read_wav(FIX / "not_wake_speech.wav")
    fb, out = feedback(confirm_frames=det.confirm_frames)
    with pytest.raises(EOFError):
        asyncio.run(wake.wait_for_wake(chunks_of(mix(hiss(8.0, ROOM), zeros(1.0) + pcm + zeros(8.0))), det, fb))
    lines = out.getvalue().splitlines()
    assert len(lines) == 4 and all(line.startswith("Listening... microphone: ") for line in lines)
    assert "microphone: OK" in lines[1] and fb.best < 0.5


def test_recorded_speech_played_very_quietly_gets_the_hint():
    """The same clip at about a hundredth of its level, again and again for 14 s."""
    from freefall.audio.sources import read_wav

    det = real_detector()
    pcm, _ = read_wav(FIX / "not_wake_speech.wav")
    faint = scaled(pcm, 0.012) * 3
    fb, out = feedback(confirm_frames=det.confirm_frames)
    with pytest.raises(EOFError):
        asyncio.run(wake.wait_for_wake(chunks_of(mix(hiss(14.0, 3), faint)), det, fb))
    lines = out.getvalue().splitlines()
    assert lines.count(wake.QUIET_MIC) == 1 and lines.index(wake.QUIET_MIC) == 4
    assert all("microphone: quiet" in line for line in lines if line != wake.QUIET_MIC)
