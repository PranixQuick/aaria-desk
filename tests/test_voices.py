"""Aaria Desk on-laptop reply voices (Piper) for languages Windows lacks."""

from __future__ import annotations

import hashlib
import io
import types
import zipfile

import httpx
import pytest

from freefall.audio import speak, voices


@pytest.fixture(autouse=True)
def models(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEFALL_MODELS_DIR", str(tmp_path))
    return tmp_path


def fake_voice(monkeypatch, model=b"onnx-bytes", config=b'{"audio": {}}'):
    v = voices.Voice(
        "te_IN-test-medium",
        ("te/x.onnx", len(model), "sha256", hashlib.sha256(model).hexdigest()),
        ("te/x.onnx.json", len(config), "gitsha1", hashlib.sha1(b"blob %d\0" % len(config) + config).hexdigest()),
        "credit",
    )
    monkeypatch.setitem(voices.VOICES, "te", v)
    return model, config


def zip_bytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def client(routes):
    def handler(req):
        for key, body in routes.items():
            if str(req.url).endswith(key):
                return httpx.Response(200, content=body)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_install_checks_every_file_and_then_is_ready(monkeypatch):
    model, config = fake_voice(monkeypatch)
    z = zip_bytes({"piper/piper.exe": b"exe", "piper/espeak-ng-data/te_dict": b"d"})
    monkeypatch.setattr(voices, "PIPER_ZIP", ("https://e/piper.zip", len(z), hashlib.sha256(z).hexdigest()))
    assert not voices.ready("te")
    voices.install("te", http=client({"piper.zip": z, "x.onnx": model, "x.onnx.json": config}))
    assert voices.ready("te") and voices.piper_exe().read_bytes() == b"exe"


def test_a_wrong_file_is_refused_and_nothing_looks_installed(monkeypatch):
    fake_voice(monkeypatch)
    z = zip_bytes({"piper/piper.exe": b"exe"})
    monkeypatch.setattr(voices, "PIPER_ZIP", ("https://e/piper.zip", len(z), hashlib.sha256(z).hexdigest()))
    with pytest.raises(voices.VoiceError, match="not the expected one"):
        voices.install("te", http=client({"piper.zip": z, "x.onnx": b"tampered!!", "x.onnx.json": b"{}"}))
    assert not voices.ready("te")


def test_a_zip_with_paths_outside_its_folder_is_refused(monkeypatch):
    fake_voice(monkeypatch)
    z = zip_bytes({"../evil.exe": b"x"})
    monkeypatch.setattr(voices, "PIPER_ZIP", ("https://e/piper.zip", len(z), hashlib.sha256(z).hexdigest()))
    with pytest.raises(voices.VoiceError, match="unexpected layout"):
        voices.install("te", http=client({"piper.zip": z}))


def test_speak_runs_piper_then_plays_and_text_goes_on_stdin(monkeypatch, models):
    fake_voice(monkeypatch)
    monkeypatch.setattr(voices, "ready", lambda lang: True)
    calls = []

    def run(cmd, input=None, **kw):
        calls.append((cmd, input))
        if "--output_file" in cmd:
            with open(cmd[cmd.index("--output_file") + 1], "wb") as f:
                f.write(b"RIFF" + b"\0" * 100)
        return types.SimpleNamespace(returncode=0)

    assert voices.speak("te", "నమస్కారం", run=run) == 0
    piper, play = calls
    assert "నమస్కారం" not in " ".join(piper[0]) and piper[1] == "నమస్కారం".encode()
    assert play[0][0] == "powershell.exe" and play[1].decode().strip().endswith(".wav")


def test_no_voice_means_3(monkeypatch):
    assert voices.speak("te", "x", run=lambda *a, **k: None) == 3
    assert not voices.ready("xx")


def test_best_speaker_uses_the_laptop_voice_only_when_windows_has_none(monkeypatch):
    monkeypatch.setattr(speak, "windows_speaker", lambda c, t: 3)
    monkeypatch.setattr(voices, "ready", lambda lang: lang == "te")
    monkeypatch.setattr(voices, "speak", lambda lang, text: 0)
    assert speak.best_speaker("te-IN", "x") == 0
    assert speak.best_speaker("hi-IN", "x") == 3
    monkeypatch.setattr(speak, "windows_speaker", lambda c, t: 0)
    assert speak.best_speaker("te-IN", "x") == 0


def test_the_no_voice_note_names_the_install_command_only_where_one_exists():
    assert "freefall voice install te" in speak.no_voice_note("te-IN")
    assert "voice install" not in speak.no_voice_note("hi-IN")


def test_voice_is_a_cli_command():
    from freefall.cli import build_parser

    args = build_parser().parse_args(["voice", "status"])
    assert args.language == "te" and args.func.__name__ == "cmd_voice"
