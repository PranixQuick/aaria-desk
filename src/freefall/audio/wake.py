"""Aaria Desk "Hey Aaria" wake word (AD-3), on this computer.

The model is Pranix's own "Hey Aaria" detector (PranixQuick/pranix-aaria,
wakeword/; Apache-2.0), on openWakeWord's Apache-2.0 audio front end. It runs
with ONNX Runtime and numpy, which the Windows MSI's brain already ships for
on-device speech. Nothing is sent anywhere: the microphone audio is scored
80 ms at a time and dropped.

Measured on unseen voices at the shipped threshold 0.84: 92% of "Hey Aaria"
wake it in a quiet room, 77% over noise, about 0.3 false wakes an hour
(wakeword/EVAL.md in pranix-aaria).

    det = Detector()
    for frame in frames_of_1280_int16_samples:   # 80 ms at 16 kHz
        if det.detect(frame): ...                # once per spoken "Hey Aaria"

While it waits, Feedback (AD-14) shows the person that it is listening and
what it hears: the microphone level in a word and how close to "Hey Aaria"
the sound came, now and at best.
"""

from __future__ import annotations

import array
import json
import math
import os
import textwrap
from pathlib import Path
from typing import AsyncIterator, TextIO

from .vad import EnergyVAD, rms_dbfs

MODELS = Path(__file__).resolve().parent / "wake_models"
RATE = 16000
FRAME = 1280  # 80 ms at 16 kHz
MEL_CONTEXT = 480  # extra samples the mel model sees each step (3 x 160)
MEL_WINDOW = 76  # mel frames per embedding
N_EMB = 16  # embeddings per decision
# SHA-256 of the files this code was checked with (pranix-aaria wakeword/models).
HASHES = {
    "melspectrogram.onnx": "ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f",
    "embedding_model.onnx": "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f",
    "hey_aaria.onnx": "190e57a0eb0c4865434214b4a2e1a2ea5afce32b636218309b828e7051ce0279",
}


class WakeUnavailable(RuntimeError):
    """The wake word cannot run here. The message is for the user."""


def model_config(models: Path = MODELS) -> dict:
    p = models / "hey_aaria.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def check_models(models: Path = MODELS) -> None:
    """Raise WakeUnavailable unless every model file is there with its hash."""
    import hashlib

    for name, want in HASHES.items():
        p = models / name
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != want:
            raise WakeUnavailable(f"The Hey Aaria model file {name} is missing or changed. Reinstall Aaria Desk.")


class Detector:
    def __init__(self, threshold: float | None = None, models: Path = MODELS):
        try:
            import numpy as np
            import onnxruntime as ort
        except ImportError as exc:
            raise WakeUnavailable(
                "Hey Aaria needs the on-device speech engine, which this brain does not have."
            ) from exc
        check_models(models)
        self.np = np
        o = ort.SessionOptions()
        o.intra_op_num_threads = 1
        self.mel = ort.InferenceSession(str(models / "melspectrogram.onnx"), o)
        self.emb = ort.InferenceSession(str(models / "embedding_model.onnx"), o)
        self.head = ort.InferenceSession(str(models / "hey_aaria.onnx"), o)
        cfg = model_config(models)
        self.threshold = float(cfg.get("threshold", 0.5)) if threshold is None else threshold
        self.confirm_frames = int(cfg.get("confirm_frames", 1))
        self.refractory_frames = int(cfg.get("refractory_ms", 2000)) // 80
        self.reset()

    def reset(self) -> None:
        np = self.np
        self.audio = np.zeros(FRAME + MEL_CONTEXT, np.float32)
        self.mels = np.ones((MEL_WINDOW, 32), np.float32)  # openWakeWord starts with ones
        self.embs = np.zeros((N_EMB, 96), np.float32)
        self.frames_seen = 0
        self.run = 0
        self.cooldown = 0
        self.score = 0.0  # of the newest frame

    def process(self, frame) -> float:
        """Feed exactly 1280 int16 samples (array or bytes); the score 0..1."""
        np = self.np
        if isinstance(frame, (bytes, bytearray)):
            frame = np.frombuffer(frame, dtype=np.int16)
        if len(frame) != FRAME:
            raise ValueError(f"a frame is {FRAME} samples, not {len(frame)}")
        self.audio = np.concatenate([self.audio[FRAME:], frame.astype(np.float32)])
        mel = self.mel.run(None, {self.mel.get_inputs()[0].name: self.audio[None]})[0]
        mel = np.squeeze(mel) / 10.0 + 2.0  # openWakeWord's fixed transform
        self.mels = np.vstack([self.mels, mel])[-MEL_WINDOW * 2 :]
        win = self.mels[-MEL_WINDOW:][None, :, :, None]
        e = self.emb.run(None, {self.emb.get_inputs()[0].name: win})[0].reshape(96)
        self.embs = np.vstack([self.embs[1:], e])
        self.frames_seen += 1
        if self.frames_seen < N_EMB:  # warm-up: 1.28 s
            self.score = 0.0
        else:
            self.score = float(self.head.run(None, {"input": self.embs[None]})[0][0, 0])
        return self.score

    def detect(self, frame) -> bool:
        """True exactly once per spoken "Hey Aaria"."""
        s = self.process(frame)
        if self.cooldown > 0:
            self.cooldown -= 1
            self.run = 0
            return False
        self.run = self.run + 1 if s >= self.threshold else 0
        if self.run >= self.confirm_frames:
            self.run, self.cooldown = 0, self.refractory_frames
            return True
        return False


# What the person waiting at 'Say "Hey Aaria"' is shown (AD-14).
REPORT_FRAMES = 25  # one status line every 2 s (25 frames of 80 ms)
HINT_REPORTS = 5  # the quiet-microphone sentence looks back over 10 s
SHOW_SCORE = 0.05  # --scores prints every score above this
# The microphone level is the loudest 80 ms of a status line's 2 s, in dBFS:
# 0 is the loudest a microphone can send, and speech at a laptop is usually
# between -30 and -15.
QUIET_DBFS = -35.0  # below: "quiet"
LOUD_DBFS = -9.0  # from here, or with a sample at the limit: "loud" (speech this loud is cut off)
# Too quiet for the request that follows "Hey Aaria". The recorder
# (vad.EnergyVAD) opens above its min_db; measured with the recorded sentence
# (4.0 s kept at -30 dBFS), it keeps 3.2 s at -41, 1.2 s at -43 and nothing
# at -45. The wake word is not what fails first: the shipped model still wakes
# on the held-out clip at 1/190 of its level (loudest frame -64 dBFS), and
# stops waking once hiss comes within about 6 dB of the voice.
TOO_QUIET_DBFS = EnergyVAD.min_db + 5.0
# A try at "Hey Aaria" that Aaria half-heard: the score reaches NEAR_SCORE and
# stays there for as long as waking needs. Measured with the shipped model: a
# voice 4 to 8 dB above the hiss scores 0.2 to 0.8 when it does not wake;
# speech that is not "Hey Aaria" stays under 0.12 and noise alone at 0.00.
# Tries less than TRY_GAP_FRAMES apart count as one, like the detector's own
# pause after it wakes.
NEAR_SCORE = 0.2
TRY_GAP_FRAMES = 25
QUIET_MIC = "Your microphone is very quiet — move closer or raise the mic level in Windows Sound settings."


def level_name(loudest_dbfs: float, heard: bool = True, clipped: bool = False) -> str:
    """The microphone level in a word. `heard` is False when every sample was
    zero (a muted, blocked or switched-off microphone sends exactly nothing;
    an open one almost never does); `clipped` when a sample was at the limit."""
    if not heard:
        return "no sound"
    if clipped or loudest_dbfs >= LOUD_DBFS:
        return "loud"
    if loudest_dbfs < QUIET_DBFS:
        return "quiet"
    return "OK"


def _shown(score: float) -> str:
    """Two decimals, cut and not rounded: 0.839 must not read as the 0.84 that wakes it."""
    return f"{math.floor(score * 100 + 1e-9) / 100:.2f}"


class Feedback:
    """Shows the person that Aaria is listening and what it hears while it
    waits for "Hey Aaria". Give it every 80 ms frame with its score; it writes
    to `out`:

      - every 2 s a status line: the microphone level in a word (no sound,
        quiet, OK, loud) and the "Hey Aaria" score, now (these 2 s) and the
        best so far, beside the score that wakes it. A score counts once it
        is kept up for `confirm_frames` frames in a row, which is what waking
        needs, so the number reaches the threshold exactly when Aaria wakes.
        A microphone that has sent nothing at all for 10 s is asked about in
        the line itself (is it muted?);
      - QUIET_MIC, once, when for 10 s nothing was louder than TOO_QUIET_DBFS
        and Aaria half-heard two tries at "Hey Aaria" in that time. The tries
        are what tells a person speaking from a silent room, a television
        next door or a fan, none of which is told its microphone is quiet.
        woke_too_quiet() is the same check on the "Hey Aaria" that woke it;
      - with `scores`, every score above SHOW_SCORE as it happens and the
        levels in numbers, to find out why it does not wake.

    With `inplace` (a console window) the status line is drawn again where it
    is, so it does not push everything else out of the window. A level is one
    number per frame: nothing is kept or sent. A write that fails turns the
    feedback off, never the listening."""

    def __init__(
        self,
        threshold: float,
        out: TextIO,
        *,
        confirm_frames: int = 1,
        scores: bool = False,
        inplace: bool = False,
    ):
        self.threshold = threshold
        self.out = out
        self.confirm_frames = max(1, confirm_frames)
        self.scores = scores
        self.inplace = inplace and not scores  # score lines scroll, so the status scrolls with them
        self.best = 0.0  # the best kept score so far
        self.hinted = False  # QUIET_MIC has been said
        self.loudest: float | None = None  # dBFS, of the newest status line's 2 s
        self._frames = 0  # frames so far
        self._last: list[float] = []  # the newest confirm_frames scores
        self._now = 0.0  # the best kept score since the last status line
        self._near_at = -TRY_GAP_FRAMES - 1  # the newest frame whose kept score was a try
        self._tries: list[int] = []  # the frame each try began at
        self._tail: list[float] = []  # dBFS of the newest REPORT_FRAMES frames
        self._levels: list[float] = []  # dBFS of each frame since the last status line
        self._heard = False  # one of those frames had a sample that is not zero
        self._clipped = False  # one of them had a sample at the limit
        self._before: tuple[list[float], bool, bool] = ([], False, False)  # the same three, one status line back
        self._recent: list[float] = []  # the loudest dBFS of each of the newest HINT_REPORTS status lines
        self._silent = 0  # status lines in a row with no sound at all
        self._lines = 0  # status lines so far
        self._drawn = 0  # width of the status line on screen, when drawn in place
        self._open = True  # False once a write failed

    def frame(self, pcm: bytes, score: float) -> None:
        """One 80 ms frame and the score the detector gave it."""
        samples = array.array("h")
        samples.frombytes(pcm[: len(pcm) // 2 * 2])
        db = rms_dbfs(pcm)
        self._frames += 1
        self._levels.append(db)
        self._tail = (self._tail + [db])[-REPORT_FRAMES:]
        if samples:
            high, low = max(samples), min(samples)
            self._heard = self._heard or high != 0 or low != 0
            self._clipped = self._clipped or high >= 32767 or low <= -32768
        self._last = (self._last + [score])[-self.confirm_frames :]
        if len(self._last) == self.confirm_frames:
            kept = min(self._last)
            self.best = max(self.best, kept)
            self._now = max(self._now, kept)
            if kept >= NEAR_SCORE:
                if self._frames - self._near_at > TRY_GAP_FRAMES:
                    self._tries.append(self._frames)
                self._near_at = self._frames
        if self.scores:
            if self._frames == 1:
                self._line("Each score is for about the 2 s of sound before it, heard at the level beside it.")
                self._line(
                    f"0 dB is the loudest a microphone can send. Aaria wakes when {self.confirm_frames} scores "
                    f"in a row reach {self.threshold:.2f}."
                )
            if score > SHOW_SCORE:
                self._line(f"  score {_shown(score)}, heard at {max(self._tail):.0f} dB")
        if len(self._levels) >= REPORT_FRAMES:
            self._report()

    def finish(self) -> None:
        """The waiting is over (woken, or the microphone stopped): say what
        the last 2 s were like, and end a status line drawn in place."""
        if self._levels:
            self._status(self._take(last=True)[0])
        if self._drawn:
            self._write("\n")
            self._drawn = 0

    def woke_too_quiet(self) -> bool:
        """After finish(), when "Hey Aaria" woke it: True, once, if even that
        was too quiet for the recorder. The request that follows would be cut
        short or lost, so this is the moment to say() QUIET_MIC."""
        if self.hinted or self.loudest is None or self.loudest >= TOO_QUIET_DBFS:
            return False
        self.hinted = True
        return True

    def say(self, text: str) -> None:
        """A line of its own, broken between words in a console window."""
        self._line(text)

    def _report(self) -> None:
        text, loudest = self._take()
        self._recent = (self._recent + [loudest])[-HINT_REPORTS:]
        since = self._frames - HINT_REPORTS * REPORT_FRAMES
        self._tries = [began for began in self._tries if began > since]
        if (
            not self.hinted
            and len(self._recent) == HINT_REPORTS
            and all(db < TOO_QUIET_DBFS for db in self._recent)
            and len(self._tries) >= 2
        ):
            self.hinted = True
            self._line(QUIET_MIC)
        self._status(text)

    def _take(self, last: bool = False) -> tuple[str, float]:
        """The status text for the frames since the last status line, and
        their loudest level. The `last` line looks at the last 2 s, not only
        at the frames left over, so it still holds the "Hey Aaria" that woke it."""
        levels, heard, clipped = self._levels, self._heard, self._clipped
        if last:
            levels = (self._before[0] + levels)[-REPORT_FRAMES:]
            heard, clipped = heard or self._before[1], clipped or self._before[2]
        else:
            self._silent = 0 if heard else self._silent + 1
        self._before = (self._levels, self._heard, self._clipped)
        now, self._now = self._now, 0.0
        self._levels, self._heard, self._clipped = [], False, False
        loudest, quietest = max(levels), min(levels)
        self.loudest = loudest
        if not heard and self._silent >= HINT_REPORTS:
            text = "microphone: no sound. Is it muted or switched off?"
        else:
            text = (
                f'microphone: {level_name(loudest, heard, clipped)}; "Hey Aaria" now {_shown(now)}, '
                f"best {_shown(self.best)} (needs {self.threshold:.2f})"
            )
        if self.scores:
            text += f"; loudest {loudest:.0f} dB, quietest {quietest:.0f} dB"
        return text, loudest

    def _status(self, text: str) -> None:
        self._lines += 1
        if not self.inplace:
            self._write(f"Listening... {text}\n")
            return
        # Dots that move show it is alive when nothing else on the line changes.
        cols = self._columns() - 1
        line = f"Listening{'.' * ((self._lines - 1) % 3 + 1):<3} {text}"[:cols]
        self._write("\r" + line.ljust(min(self._drawn, cols)))
        self._drawn = len(line)

    def _line(self, text: str) -> None:
        """A line of its own; a status line drawn in place makes room for it."""
        if self._drawn:
            self._write("\r" + " " * self._drawn + "\r")
            self._drawn = 0
        if self.inplace:  # a console window breaks a long line in the middle of a word
            text = textwrap.fill(text, self._columns() - 1)
        self._write(text + "\n")

    def _columns(self) -> int:
        try:
            return max(os.get_terminal_size(self.out.fileno()).columns, 20)
        except (AttributeError, OSError, ValueError):
            return 80

    def _write(self, text: str) -> None:
        if not self._open:
            return
        try:
            self.out.write(text)
            self.out.flush()
        except (OSError, ValueError):
            self._open = False


async def wait_for_wake(
    chunks: AsyncIterator[tuple[bytes, int]], detector: Detector, feedback: Feedback | None = None
) -> None:
    """Return once "Hey Aaria" is heard in `chunks` (16 kHz int16 mono).
    Raises WakeUnavailable for another rate; returns at the end of the stream
    only by raising EOFError. `feedback` is shown every frame and its score."""
    buf = bytearray()
    step = FRAME * 2
    async for pcm, rate in chunks:
        if rate != RATE:
            raise WakeUnavailable(f"Hey Aaria needs 16 kHz audio, not {rate} Hz")
        buf.extend(pcm)
        while len(buf) >= step:
            frame, buf = bytes(buf[:step]), buf[step:]
            woke = detector.detect(frame)
            if feedback is not None:
                feedback.frame(frame, detector.score)
            if woke:
                return
    raise EOFError("the microphone stopped before Hey Aaria was heard")
