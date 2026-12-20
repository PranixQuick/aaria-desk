"""Aaria Desk spoken replies on Windows (AD-4): audio/speak.py."""

from __future__ import annotations

import io

from freefall.audio import speak


class Src(io.BytesIO):
    def fileno(self):  # like a pipe that has no OS handle in tests
        raise OSError


def relay(data: bytes, language="te", code=0):
    calls = []

    def speaker(culture, text):
        calls.append((culture, text))
        return code

    out = io.BytesIO()
    speak.relay(Src(data), out, language, speaker)
    return out.getvalue(), calls


def test_output_passes_through_unchanged_and_say_lines_are_spoken():
    data = "session s1 with brain\nc1 ok=true \nsay: మీ PR లు తెరిచాను\nsay: Done.\n".encode()
    out, calls = relay(data)
    assert out == data
    assert calls == [("te-IN", "మీ PR లు తెరిచాను"), ("te-IN", "Done.")]


def test_language_picks_the_voice_culture():
    assert speak.culture_for("hi") == "hi-IN"
    assert speak.culture_for("te") == "te-IN"
    assert speak.culture_for("") == "en-IN"
    assert speak.culture_for("EN") == "en-IN"


def test_no_voice_for_the_language_is_said_once_in_text():
    out, calls = relay(b"say: one\nsay: two\n", "te", code=3)
    assert len(calls) == 2
    assert out.decode().count("no Telugu voice") == 1


def test_no_voice_is_said_for_a_last_line_without_newline_too():
    # A PowerShell pipe ("say: ..." | freefall speak) sends one line with no newline.
    out, _ = relay("say: నమస్కారం".encode(), "te", code=3)
    assert out.decode().count("no Telugu voice") == 1
    out, _ = relay(b"say: one\nsay: two", "te", code=3)
    assert out.decode().count("no Telugu voice") == 1


def test_only_say_lines_are_spoken_and_long_ones_are_cut():
    assert speak.say_text("c3 ok=false say: not this") is None
    assert speak.say_text("log: say: nor this") is None
    assert len(speak.say_text("say: " + "a " * 1000)) == speak.MAX_SAY


def test_a_last_line_without_newline_is_still_spoken():
    _, calls = relay(b"say: bye")
    assert calls == [("te-IN", "bye")]


def test_the_text_goes_to_powershell_on_stdin_never_on_the_command_line(monkeypatch):
    seen = {}

    def fake_run(argv, input, **kw):
        seen["argv"], seen["input"] = argv, input

        class R:
            returncode = 0

        return R()

    monkeypatch.setattr(speak.subprocess, "run", fake_run)
    assert speak.windows_speaker("hi-IN", 'x"; Remove-Item C:\\ -Recurse; "') == 0
    assert all("Remove-Item C:" not in a for a in seen["argv"])
    assert seen["input"].decode() == 'hi-IN\nx"; Remove-Item C:\\ -Recurse; "'
    assert seen["argv"][0] == "powershell.exe" and "-NoProfile" in seen["argv"]


def test_the_launcher_reads_replies_aloud_unless_switched_off():
    from pathlib import Path

    start = (Path(__file__).parents[1] / "clients/windows/packaging/freefall.cmd").read_text(encoding="ascii")
    assert start.isascii()
    # both the typed/spoken path and the hands-free path
    assert start.count('if /i "!AARIA_SPEAK!"=="on" (') == 2
    assert start.count('"!PY!" -I -B -m freefall.cli speak --language "!AARIA_LANGUAGE!" < "!SPOKEN!"') == 2
    # off: the client runs exactly as before
    assert start.count(') else (\n  "!CLIENT!" !AARIA_MODE_ARG! --text "!TASK!"\n)') == 2


def test_speak_reads_a_real_file_on_stdin(tmp_path):
    f = tmp_path / "out.txt"
    f.write_bytes("c1 ok=true \nsay: నమస్తే\n".encode())
    calls = []
    out = io.BytesIO()
    with f.open("rb") as src:
        speak.relay(src, out, "te", lambda c, t: calls.append((c, t)) or 0)
    assert out.getvalue() == f.read_bytes() and calls == [("te-IN", "నమస్తే")]


import subprocess  # noqa: E402
import sys  # noqa: E402

import pytest  # noqa: E402


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows PowerShell")
def test_the_powershell_speaker_script_parses_on_windows():
    done = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$null = [ScriptBlock]::Create([Console]::In.ReadToEnd()); 'parsed'",
        ],
        input=speak.PS_SCRIPT.encode("utf-8"),
        capture_output=True,
        timeout=60,
    )
    assert done.returncode == 0 and b"parsed" in done.stdout, done.stderr


def test_guide_mode_knows_the_pranix_products_and_never_takes_secrets():
    from freefall.brain.prompt import system_prompt

    g = system_prompt(guide=True, platform="windows")
    assert "EdProSys (edprosys.com)" in g and "QuickScanZ (quickscanz.com)" in g
    assert "Telugu, Hindi or English" in g and "passwords, OTPs, card or bank numbers" in g
    assert "EdProSys" not in system_prompt(platform="windows"), "only Guide mode carries it"
