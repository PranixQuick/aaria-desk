"""Aaria Desk spoken replies on Windows (AD-4), on this computer, no key.

`freefall speak` sits after the Windows client in a pipe: it passes the
client's output through unchanged (as it arrives, so prompts still show) and
reads each `say: ...` line aloud with a voice Windows already has. It picks a
voice for the chosen language (Telugu te-IN, Hindi hi-IN, English), using the
Windows speech voices (Windows.Media.SpeechSynthesis: the ones Narrator uses)
and, if none fits, the older desktop voices. When this laptop has no voice for
the language it says so once, in text, and stays quiet.

The text goes to PowerShell on standard input, never on its command line, so
nothing in a reply can become part of a command.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import BinaryIO, Callable

SAY_PREFIX = "say: "
CULTURES = {"te": "te-IN", "hi": "hi-IN", "en": "en-IN"}
MAX_SAY = 600  # characters read aloud from one reply

# Reads "<culture>\n<text>" from stdin; exit 0 spoken, 3 no voice for that language.
PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.Encoding]::UTF8
$culture = [Console]::In.ReadLine()
$text = [Console]::In.ReadToEnd()
$lang = $culture.Split('-')[0]
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
  $voices = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices
  $v = $voices | Where-Object { $_.Language -eq $culture } | Select-Object -First 1
  if (-not $v) { $v = $voices | Where-Object { $_.Language.StartsWith($lang + '-') } | Select-Object -First 1 }
  if ($v) {
    $s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
    $s.Voice = $v
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
      $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
    $op = $s.SynthesizeTextToStreamAsync($text)
    $task = $asTask.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null, @($op))
    $task.Wait()
    $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($task.Result)
    $player = New-Object System.Media.SoundPlayer $stream
    $player.PlaySync()
    exit 0
  }
} catch { }
Add-Type -AssemblyName System.Speech
$d = New-Object System.Speech.Synthesis.SpeechSynthesizer
$m = $d.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name.StartsWith($lang + '-') } | Select-Object -First 1
if (-not $m) { exit 3 }
$d.SelectVoice($m.VoiceInfo.Name)
$d.Speak($text)
exit 0
"""


def culture_for(language: str) -> str:
    return CULTURES.get((language or "").strip().lower()[:2], "en-IN")


def say_text(line: str) -> str | None:
    """The words to read aloud from one client output line, or None."""
    s = line.rstrip("\r\n")
    if not s.startswith(SAY_PREFIX):
        return None
    words = " ".join(s[len(SAY_PREFIX) :].split())
    return words[:MAX_SAY] or None


def windows_speaker(culture: str, text: str) -> int:
    """Speak `text` with a Windows voice for `culture`; the PowerShell exit code."""
    done = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", PS_SCRIPT],
        input=f"{culture}\n{text}".encode("utf-8"),
        capture_output=True,
        timeout=120,
        check=False,
    )
    return done.returncode


def best_speaker(culture: str, text: str) -> int:
    """A Windows voice for `culture`, else the on-laptop voice (voices.py) if
    one is installed for that language; 3 when neither exists."""
    code = windows_speaker(culture, text)
    if code == 3:
        from . import voices

        if voices.ready(culture[:2]):
            return voices.speak(culture[:2], text)
    return code


NO_VOICE = (
    "(Aaria Desk: this laptop has no {name} voice to read replies aloud.{fix} Or add a Windows voice in "
    "Settings > Time & language > Speech.)"
)


def no_voice_note(culture: str) -> str:
    from . import voices

    code = culture[:2]
    fix = f" Run: freefall voice install {code} (free, on this laptop)." if code in voices.VOICES else ""
    return NO_VOICE.format(name=NAMES.get(code, culture), fix=fix) + "\n"


NAMES = {"te": "Telugu", "hi": "Hindi", "en": "English"}


def relay(
    src: BinaryIO,
    dst: BinaryIO,
    language: str,
    speaker: Callable[[str, str], int] = best_speaker,
) -> int:
    """Copy `src` to `dst` as it arrives; speak every say line. Returns 0."""
    culture = culture_for(language)
    warned = False
    pending = b""
    while True:
        chunk = os.read(src.fileno(), 4096) if hasattr(src, "fileno") and _has_fd(src) else src.read(4096)
        if not chunk:
            break
        dst.write(chunk)
        dst.flush()
        pending += chunk
        *lines, pending = pending.split(b"\n")
        for raw in lines:
            text = say_text(raw.decode("utf-8", "replace"))
            if text and speaker(culture, text) == 3 and not warned:
                warned = True
                note = no_voice_note(culture)
                dst.write(note.encode("utf-8"))
                dst.flush()
    text = say_text(pending.decode("utf-8", "replace"))
    if text and speaker(culture, text) == 3 and not warned:
        # The last line had no newline (e.g. a PowerShell pipe): still say why it was silent.
        note = no_voice_note(culture)
        dst.write(note.encode("utf-8"))
        dst.flush()
    return 0


def _has_fd(stream) -> bool:
    try:
        stream.fileno()
        return True
    except (OSError, ValueError, AttributeError):
        return False


def run(args) -> int:
    return relay(sys.stdin.buffer, sys.stdout.buffer, args.language)
