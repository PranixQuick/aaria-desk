"""Aaria Desk: listen once, on this computer, and return the words.

`freefall hear` records from the microphone until you stop talking (or a time
limit), turns the speech into text with an on-device model by default, and
prints only the text. The Windows launcher uses it so a task can be spoken
instead of typed; the text then goes to the brain like a typed task.

By default the audio never leaves the machine: the default engine is the
on-device Whisper model (`whisper:small`, which understands Telugu, Hindi and
English). A hosted speech service is used only when the user names one with
--stt.

With --wake it waits for "Hey Aaria" first (audio/wake.py). While it waits it
shows what the microphone hears, and when it wakes it plays a short tone, so
the person knows to speak without watching the window (AD-14).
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


# No "press Enter": the launcher listens again by itself (AD-13), or waits for
# the next "Hey Aaria".
NOT_HEARD = "I did not hear anything."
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


BEEP_HZ = 880  # the tone when "Hey Aaria" is heard
BEEP_MS = 150
# The microphone hears that tone from the laptop's own speakers. The audio
# from while it played, and this long after for the room to go quiet again,
# is dropped: it is not part of the request.
BEEP_TAIL_S = 0.15


def wake_beep() -> bool:
    """A short tone when "Hey Aaria" is heard, so the person knows to speak
    without watching the window. Windows only (winsound comes with Python);
    AARIA_BEEP=off (or 0, no, false) turns it off. True when it played."""
    import os
    import sys

    if sys.platform != "win32":
        return False
    if os.environ.get("AARIA_BEEP", "").strip().lower() in ("off", "0", "no", "false"):
        return False
    try:
        import winsound

        winsound.Beep(BEEP_HZ, BEEP_MS)
    except (ImportError, RuntimeError):  # no winsound in this Python, or nothing to play it on
        return False
    return True


async def skip_audio(chunks: AsyncIterator[tuple[bytes, int]], seconds: float) -> None:
    """Drop the next `seconds` of audio from `chunks` (whole chunks, counted in samples)."""
    left = None
    async for pcm, rate in _flowing(chunks, 0.0):
        if left is None:
            left = round(seconds * rate)
        left -= len(pcm) // 2
        if left <= 0:
            return


def print_words(text: str) -> None:
    """The words on stdout, as UTF-8 whatever this computer's code page is.

    The Windows launcher sends this output to a file and reads it back as
    UTF-8. Python writes a file in the Windows code page instead (cp1252 on
    most laptops, which has no Telugu or Hindi letters), and the launcher's
    PYTHONIOENCODING cannot change that: it starts Python with -I, which
    ignores it. So a Telugu or Hindi request stopped here with an error and
    never reached the launcher."""
    import sys

    switch = getattr(sys.stdout, "reconfigure", None)
    if switch is not None:
        try:
            switch(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # a stream that cannot switch: print as it is
            pass
    print(text, flush=True)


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
            raise NothingHeard(NOT_HEARD)
    if vad is not None:
        for e in vad.flush():
            return e.pcm, rate
    raise NothingHeard(NOT_HEARD)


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
        raise NothingHeard(NOT_HEARD)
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
            from .wake import QUIET_MIC, Feedback, wait_for_wake

            print('Say "Hey Aaria"...', file=sys.stderr, flush=True)
            feedback = Feedback(
                detector.threshold,
                sys.stderr,
                confirm_frames=detector.confirm_frames,
                scores=getattr(args, "scores", False),
                inplace=sys.stderr.isatty(),
            )
            try:
                # _flowing: a microphone that stops sending (blocked, unplugged, the
                # laptop woke from sleep) ends the wait with MIC_SILENT instead of
                # leaving the window waiting, and the launcher starts it again.
                await wait_for_wake(_flowing(chunks, args.wait), detector, feedback)
            finally:
                feedback.finish()
            beeped = await asyncio.to_thread(wake_beep)
            print("Yes? Listening.", file=sys.stderr, flush=True)
            if feedback.woke_too_quiet():
                feedback.say(QUIET_MIC)
            if beeped:
                await skip_audio(chunks, BEEP_MS / 1000 + BEEP_TAIL_S)
        listen = hear_once(chunks, stt.transcribe, wait_s=args.wait, max_s=args.max_seconds)
        if getattr(args, "or_type", False):
            print("Listening... speak now, or start typing.", file=sys.stderr, flush=True)
            return await spoken_or_typed(listen, console_keys())
        return await listen

    try:
        print_words(asyncio.run(main()))
        return 0
    except NothingHeard as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (LocalSpeechError, RuntimeError, EOFError) as exc:
        print(f"Could not listen: {exc}", file=sys.stderr)
        return 2
