"""Aaria Desk: listen once, on this computer, and return the words.

`freefall hear` records from the microphone until you stop talking (or a time
limit), turns the speech into text with an on-device model by default, and
prints only the text. The Windows launcher uses it so a task can be spoken
instead of typed; the text then goes to the brain like a typed task.

By default the audio never leaves the machine: the default engine is the
on-device Whisper model (`whisper:small`, which understands Telugu, Hindi and
English). A hosted speech service is used only when the user names one with
--stt.
"""

from __future__ import annotations

import asyncio
from typing import AsyncIterator, Awaitable, Callable

from .utterance import clean_transcript, heard_speech, looks_runaway
from .vad import EnergyVAD

# Aaria Desk's default: on this computer, multilingual (te, hi, en and more).
DEFAULT_STT = "whisper:small"
# Languages Aaria Desk offers by name; any ISO 639-1 code also works.
AARIA_LANGUAGES = {"te": "Telugu", "hi": "Hindi", "en": "English"}


class ConsoleKeys:
    """The Windows console keyboard, so a task can be typed while Aaria listens."""

    def __init__(self):
        import msvcrt  # Windows only; ImportError elsewhere

        self._m = msvcrt

    def pressed(self) -> bool:
        return bool(self._m.kbhit())

    def read_line(self) -> str:
        import sys

        first = self._m.getwch()
        if first in "\r\n":
            return ""
        sys.stderr.write(first)
        sys.stderr.flush()
        return first + input()


def console_keys():
    try:
        return ConsoleKeys()
    except ImportError:
        return None


async def spoken_or_typed(listen: Awaitable[str], keys) -> str:
    """Whichever comes first: the spoken request (`listen`) or, once a key is
    pressed, the line typed. Listening stops as soon as typing starts."""
    task = asyncio.ensure_future(listen)
    try:
        while not task.done():
            if keys is not None and keys.pressed():
                task.cancel()
                try:
                    await task
                except BaseException:  # noqa: BLE001 - cancelled or failed: typing wins either way
                    pass
                return (await asyncio.to_thread(keys.read_line)).strip()
            await asyncio.sleep(0.05)
        return task.result()
    finally:
        if not task.done():
            task.cancel()


class NothingHeard(RuntimeError):
    """No speech before the wait ran out, or only noise. The message is for the user."""


GAP_S = 3.0  # longest pause between microphone chunks before giving up
MIC_SILENT = (
    "Your microphone sent no sound. Check Windows Settings > Privacy & security > "
    "Microphone (let desktop apps use it), then try again."
)


async def _flowing(chunks: AsyncIterator[tuple[bytes, int]], wait_s: float) -> AsyncIterator[tuple[bytes, int]]:
    """`chunks`, but give up when the microphone delivers nothing at all: the
    first chunk must come within `wait_s` + GAP_S seconds and each later one
    within GAP_S seconds. Without this a blocked or missing microphone waits forever."""
    it = chunks.__aiter__()
    limit = max(wait_s, 0.0) + GAP_S
    while True:
        try:
            async with asyncio.timeout(limit):
                item = await it.__anext__()
        except StopAsyncIteration:
            return
        except TimeoutError:
            raise NothingHeard(MIC_SILENT) from None
        limit = GAP_S
        yield item


async def record_utterance(
    chunks: AsyncIterator[tuple[bytes, int]],
    *,
    wait_s: float = 8.0,
    max_s: float = 15.0,
    hangover_ms: int = 900,
) -> tuple[bytes, int]:
    """The first utterance from `chunks`: from when speech starts until about
    `hangover_ms` of quiet, at most `max_s` long. Raises NothingHeard when no
    speech starts within `wait_s`."""
    vad: EnergyVAD | None = None
    heard = 0.0
    rate = 16000
    started = False
    async for pcm, rate in _flowing(chunks, wait_s):
        if vad is None:
            vad = EnergyVAD(rate=rate, hangover_ms=hangover_ms, max_utterance_s=max_s)
        heard += len(pcm) / 2 / rate
        for e in vad.feed(pcm, emit_speech=False):
            if e.kind == "start":
                started = True
            elif e.kind == "end":
                return e.pcm, rate
        if not started and heard >= wait_s:
            raise NothingHeard("I did not hear anything. Press Enter and speak.")
    if vad is not None:
        for e in vad.flush():
            return e.pcm, rate
    raise NothingHeard("I did not hear anything. Press Enter and speak.")


async def hear_once(
    chunks: AsyncIterator[tuple[bytes, int]],
    transcribe: Callable[[bytes, int], Awaitable[str]],
    *,
    wait_s: float = 8.0,
    max_s: float = 15.0,
) -> str:
    """Record one utterance and return its words (noise tags removed)."""
    pcm, rate = await record_utterance(chunks, wait_s=wait_s, max_s=max_s)
    if not heard_speech(pcm, rate):
        raise NothingHeard("I did not hear anything. Press Enter and speak.")
    text = clean_transcript(await transcribe(pcm, rate))
    if not text or looks_runaway(text):
        raise NothingHeard("I heard sound but no words. Please try again.")
    return text


def run(args) -> int:
    """`freefall hear`: print the words, or a short reason on stderr and exit 2."""
    import sys

    from ..config import load_config
    from .local_speech import LocalSpeechError, is_local, problem
    from .sources import mic_chunks
    from .stt import make_stt, normalize_language

    spec = args.stt or DEFAULT_STT
    try:
        language = normalize_language(args.language)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if is_local(spec):
        why = problem(spec)
        if why:
            print(why, file=sys.stderr)
            return 3
    cfg = load_config()
    cfg.stt = spec
    cfg.stt_language = language
    stt = make_stt(spec, cfg)

    detector = None
    if getattr(args, "wake", False):
        from .wake import Detector, WakeUnavailable

        try:
            detector = Detector()
        except WakeUnavailable as exc:
            print(str(exc), file=sys.stderr)
            return 4

    async def main() -> str:
        chunks = mic_chunks()
        if detector is not None:
            from .wake import wait_for_wake

            print('Say "Hey Aaria"...', file=sys.stderr, flush=True)
            await wait_for_wake(chunks, detector)
            print("Yes? Listening.", file=sys.stderr, flush=True)
        listen = hear_once(chunks, stt.transcribe, wait_s=args.wait, max_s=args.max_seconds)
        if getattr(args, "or_type", False):
            print("Listening... speak now, or start typing.", file=sys.stderr, flush=True)
            return await spoken_or_typed(listen, console_keys())
        return await listen

    try:
        print(asyncio.run(main()), flush=True)
        return 0
    except NothingHeard as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (LocalSpeechError, RuntimeError, EOFError) as exc:
        print(f"Could not listen: {exc}", file=sys.stderr)
        return 2
