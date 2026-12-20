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
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import AsyncIterator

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
            return 0.0
        return float(self.head.run(None, {"input": self.embs[None]})[0][0, 0])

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


async def wait_for_wake(chunks: AsyncIterator[tuple[bytes, int]], detector: Detector) -> None:
    """Return once "Hey Aaria" is heard in `chunks` (16 kHz int16 mono).
    Raises WakeUnavailable for another rate; returns at the end of the stream
    only by raising EOFError."""
    buf = bytearray()
    step = FRAME * 2
    async for pcm, rate in chunks:
        if rate != RATE:
            raise WakeUnavailable(f"Hey Aaria needs 16 kHz audio, not {rate} Hz")
        buf.extend(pcm)
        while len(buf) >= step:
            frame, buf = bytes(buf[:step]), buf[step:]
            if detector.detect(frame):
                return
    raise EOFError("the microphone stopped before Hey Aaria was heard")
