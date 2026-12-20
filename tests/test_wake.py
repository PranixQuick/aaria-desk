"""Aaria Desk "Hey Aaria" (AD-3): the real model on two held-out clips."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

pytest.importorskip("onnxruntime")
np = pytest.importorskip("numpy")

from freefall.audio import wake  # noqa: E402
from freefall.audio.sources import read_wav  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "wake"


def frames(pcm: bytes):
    step = wake.FRAME * 2
    return [pcm[i : i + step] for i in range(0, len(pcm) - step + 1, step)]


def wakes(name: str) -> int:
    pcm, rate = read_wav(FIX / name)
    assert rate == wake.RATE
    det = wake.Detector()
    # a second of quiet first, as from an open microphone
    return sum(det.detect(f) for f in frames(b"\x00\x00" * wake.RATE + pcm + b"\x00\x00" * wake.RATE))


def test_hey_aaria_from_an_unseen_voice_wakes_it_once():
    assert wakes("hey_aaria_heldout_voice.wav") == 1


def test_ordinary_speech_with_similar_sounds_does_not():
    # "Mariam said the area near the market floods every year."
    assert wakes("not_wake_speech.wav") == 0


def test_the_shipped_threshold_and_rules():
    det = wake.Detector()
    assert det.threshold == pytest.approx(0.84) and det.confirm_frames == 2 and det.refractory_frames == 25


def test_a_changed_model_file_is_refused(tmp_path):
    for f in wake.MODELS.iterdir():
        (tmp_path / f.name).write_bytes(f.read_bytes())
    (tmp_path / "hey_aaria.onnx").write_bytes(b"not the model")
    with pytest.raises(wake.WakeUnavailable, match="missing or changed"):
        wake.Detector(models=tmp_path)


def test_wait_for_wake_then_the_same_stream_goes_on():
    pcm, _ = read_wav(FIX / "hey_aaria_heldout_voice.wav")
    after = b"\x11\x00" * 1600

    async def stream():
        data = b"\x00\x00" * wake.RATE + pcm + b"\x00\x00" * 8000 + after
        for i in range(0, len(data), 960):
            yield data[i : i + 960], wake.RATE

    async def go():
        chunks = stream()
        await wake.wait_for_wake(chunks, wake.Detector())
        rest = [c async for c, _ in chunks]
        return b"".join(rest)

    rest = asyncio.run(go())
    assert rest.endswith(after), "what follows Hey Aaria is still there for the request"


def test_the_stream_ending_first_is_an_error():
    async def silence():
        for _ in range(10):
            yield b"\x00\x00" * 1280, wake.RATE

    with pytest.raises(EOFError):
        asyncio.run(wake.wait_for_wake(silence(), wake.Detector()))


def test_the_model_files_ship_with_the_package():
    import tomllib

    data = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert "audio/wake_models/*" in data["tool"]["setuptools"]["package-data"]["freefall"]
    for name in wake.HASHES:
        assert (wake.MODELS / name).is_file()
