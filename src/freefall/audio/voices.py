"""Aaria Desk: reply voices that run on this laptop (Piper), for languages
Windows has no voice for. Telugu first: Windows offers no Telugu voice.

Nothing here ships inside the installer. `freefall voice install te` downloads,
on request:
  - the Piper program for Windows (MIT; it carries eSpeak NG, GPL-3.0, as its
    own files) from github.com/rhasspy/piper, release 2023.11.14-2, and
  - one voice: te_IN padmavathi (medium), trained on AI4Bharat IndicVoices-R,
    licence CC-BY-4.0 (attribution: "Voice: Piper te_IN padmavathi, trained on
    AI4Bharat IndicVoices-R, CC-BY-4.0").
Every file is checked against the size and hash below before it is used; a
stopped download never looks installed. The text read aloud never leaves the
laptop.
"""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx

PIPER_ZIP = (
    "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip",
    22477236,
    "f3c58906402b24f3a96d92145f58acba6d86c9b5db896d207f78dc80811efcea",
)
_HF = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"


@dataclass(frozen=True)
class Voice:
    name: str
    model: tuple[str, int, str, str]  # path in rhasspy/piper-voices, bytes, "sha256"|"gitsha1", hash
    config: tuple[str, int, str, str]
    credit: str


VOICES = {
    "te": Voice(
        "te_IN-padmavathi-medium",
        (
            "te/te_IN/padmavathi/medium/te_IN-padmavathi-medium.onnx",
            63516050,
            "sha256",
            "414aa5960d91ceb6e45bbdf8c27fdc71af09f205130d7be4e99470f3c2cfa57d",
        ),
        (
            "te/te_IN/padmavathi/medium/te_IN-padmavathi-medium.onnx.json",
            4974,
            "gitsha1",
            "5afaa8eee6ff257ba04497a7cbbf37bd6d513ba9",
        ),
        "Voice: Piper te_IN padmavathi, trained on AI4Bharat IndicVoices-R, CC-BY-4.0",
    ),
}


class VoiceError(Exception):
    pass


def root() -> Path:
    base = os.environ.get("FREEFALL_MODELS_DIR")
    return (Path(base).expanduser() if base else Path.home() / ".freefall/models") / "voices"


def piper_exe() -> Path:
    return root() / "piper" / "piper.exe"


def model_path(lang: str) -> Path:
    return root() / (VOICES[lang].name + ".onnx")


def ready(lang: str) -> bool:
    lang = (lang or "")[:2]
    v = VOICES.get(lang)
    if v is None:
        return False
    m = model_path(lang)
    c = m.with_suffix(".onnx.json")
    return (
        piper_exe().is_file()
        and m.is_file()
        and m.stat().st_size == v.model[1]
        and c.is_file()
        and c.stat().st_size == v.config[1]
    )


def _digest(kind: str, data: bytes) -> str:
    if kind == "gitsha1":  # a git blob id: sha1 of "blob <size>\0" + data
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    return hashlib.sha256(data).hexdigest()


def _fetch(client: httpx.Client, url: str, size: int, kind: str, want: str) -> bytes:
    try:
        r = client.get(url)
        r.raise_for_status()
    except httpx.HTTPError as exc:
        raise VoiceError(f"Download failed ({type(exc).__name__}). Check your connection and try again.") from exc
    data = r.content
    if len(data) != size or _digest(kind, data) != want:
        raise VoiceError(f"The downloaded file {url.rsplit('/', 1)[-1]} is not the expected one. Try again.")
    return data


def _write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".", suffix=".part", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        Path(tmp).replace(target)
    finally:
        Path(tmp).unlink(missing_ok=True)


def install(lang: str, http: httpx.Client | None = None) -> Path:
    if lang not in VOICES:
        raise VoiceError(f"No on-laptop voice for '{lang}'. Available: {', '.join(VOICES)}")
    v = VOICES[lang]
    client = http or httpx.Client(follow_redirects=True, timeout=httpx.Timeout(60.0))
    try:
        if not piper_exe().is_file():
            url, size, sha = PIPER_ZIP
            data = _fetch(client, url, size, "sha256", sha)
            dest = root()
            dest.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    name = Path(info.filename)
                    if name.is_absolute() or ".." in name.parts or name.parts[:1] != ("piper",):
                        raise VoiceError("The voice program download has an unexpected layout.")
                z.extractall(dest)
        for (path, size, kind, want), target in (
            (v.model, model_path(lang)),
            (v.config, model_path(lang).with_suffix(".onnx.json")),
        ):
            if not (target.is_file() and target.stat().st_size == size):
                _write(target, _fetch(client, _HF + path, size, kind, want))
    except OSError as exc:
        raise VoiceError(f"Cannot save the voice: {exc.strerror or exc}") from exc
    finally:
        if http is None:
            client.close()
    return model_path(lang)


def remove(lang: str) -> None:
    for p in (model_path(lang), model_path(lang).with_suffix(".onnx.json")):
        p.unlink(missing_ok=True)


PLAY = "$p = New-Object System.Media.SoundPlayer ([Console]::In.ReadLine()); $p.PlaySync()"


def speak(lang: str, text: str, run=subprocess.run) -> int:
    """Read `text` aloud with the on-laptop voice: 0 spoken, 3 no voice, 2 failed."""
    if not ready(lang):
        return 3
    fd, wav = tempfile.mkstemp(prefix="aaria-reply.", suffix=".wav")
    os.close(fd)
    try:
        made = run(
            [str(piper_exe()), "--model", str(model_path(lang)), "--output_file", wav],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=120,
            check=False,
        )
        if made.returncode != 0 or not Path(wav).is_file() or Path(wav).stat().st_size <= 44:
            return 2
        played = run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", PLAY],
            input=(wav + "\n").encode("utf-8"),
            capture_output=True,
            timeout=300,
            check=False,
        )
        return 0 if played.returncode == 0 else 2
    finally:
        Path(wav).unlink(missing_ok=True)


def run_cli(args) -> int:
    """`freefall voice install|status|remove te`."""
    lang = args.language
    if args.action == "status":
        print(f"{lang} {'ready' if ready(lang) else 'missing'}", flush=True)
        return 0
    if args.action == "remove":
        remove(lang)
        print("missing", flush=True)
        return 0
    if not sys.platform.startswith("win"):
        print("error On-laptop voices are for Windows.", flush=True)
        return 1
    try:
        install(lang)
    except VoiceError as exc:
        print(f"error {exc}", flush=True)
        return 1
    print(f"ready ({VOICES[lang].credit})", flush=True)
    return 0
