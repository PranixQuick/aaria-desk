"""Aaria Desk password autofill on spoken approval (AD-5b).

On a sign-in page, "fill my password" makes Aaria ask; only "yes, fill it"
(or the Telugu / Hindi phrase) within 30 seconds goes ahead. Aaria then
presses the keys that make the browser's (or password manager's) own
autofill pick the saved sign-in. Aaria never sees, hears, stores or types
the password: the only keys it sends are the autofill keys.

Rules:
- Only while the client holds frames because a sign-in page or a password
  manager is in front (never-look). Aaria never looks at the page itself.
- Never on a banking or payment page: card numbers, bank numbers, UPI PINs
  and payments stay with the founder.
- The approval is pinned to the window that was in front when Aaria asked:
  if another window is in front by then, nothing is sent.
- Windows only. The keys default to {DOWN}{ENTER} (pick the browser's first
  saved sign-in from its suggestion list); AARIA_AUTOFILL_KEYS changes them,
  e.g. "^+l" for Bitwarden. Only plain SendKeys key codes are accepted.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass

CONFIRM_S = 30.0
KEYS_ENV = "AARIA_AUTOFILL_KEYS"
DEFAULT_KEYS = "{DOWN}{ENTER}"
BROWSERS = ("msedge", "chrome", "firefox", "brave", "opera", "vivaldi")

SIGN_IN = "never-look: a sign-in or one-time-code page is in front"
PASSWORD_MANAGER = "never-look: a password manager is in front"
BANKING = "never-look: a banking or payment page is in front"

_FILL = re.compile(
    r"^(?:please\s+)?(?:auto\s*fill|autofill|fill(?:\s+in)?)\s+(?:my\s+|the\s+)?(?:password|sign[\s-]*in|login|log[\s-]*in)(?:\s+please)?$"
    r"|^(?:sign|log)\s+me\s+in$"
    r"|^పాస్\s*వర్డ్\s*(?:ఫిల్|నింపు)\s*(?:చెయ్యి|చేయి|చేయండి)?$"
    r"|^पासवर्ड\s*(?:भरो|भर\s*दो|फिल\s*करो|डालो)$",
    re.I,
)
_CONFIRM = re.compile(
    r"^(?:yes|yeah|yep|ok|okay)[,\s]+(?:please\s+)?fill(?:\s+it)?(?:\s+in)?$"
    r"|^అవును[,\s]*(?:ఫిల్|నింపు)\s*(?:చెయ్యి|చేయి|చేయండి)$"
    r"|^(?:हाँ|हां|हा)[,\s]*(?:भरो|भर\s*दो|फिल\s*करो)$",
    re.I,
)
_CANCEL = re.compile(r"^(?:no|cancel|stop|don't|do not)(?:\s+fill(?:\s+it)?)?$|^వద్దు$|^नहीं$|^मत\s*करो$", re.I)
_GREETING = re.compile(r"^(?:hey\s+)?(?:aaria|aria|ఆరియా|आरिया)[,\s]+", re.I)
# SendKeys codes only: {NAME} keys and modifier shortcuts (^ + %) such as ^+l.
# A plain letter without a modifier would type text, so it is refused.
_KEYS_OK = re.compile(r"^(?:[\^+%]*\{[A-Z0-9]{1,10}\}|[\^+%]+[a-z])+$")


def _clean(text: str) -> str:
    s = unicodedata.normalize("NFC", text or "").replace("\u200c", "").replace("\u200d", "")
    s = _GREETING.sub("", s.strip())
    s = re.sub(r"[.!?।]+$", "", s.strip()).strip()
    return " ".join(s.split())


def match(text: str, pending: bool = False) -> str | None:
    """The autofill request: fill, confirm or cancel; else None.
    Approval and cancel count only while a fill is waiting."""
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > 120:
        return None
    s = _clean(text)
    if not s:
        return None
    if pending:
        if _CONFIRM.match(s):
            return "confirm"
        if _CANCEL.match(s):
            return "cancel"
    return "fill" if _FILL.match(s) else None


def keys_from_env() -> str | None:
    """The autofill keys, or None when AARIA_AUTOFILL_KEYS is not plain key codes."""
    keys = os.environ.get(KEYS_ENV, "").strip() or DEFAULT_KEYS
    return keys if _KEYS_OK.match(keys) else None


# ---------------------------------------------------------------- Windows
_PS_PREFIX = r"""
$ErrorActionPreference = 'Stop'
Add-Type -Namespace AariaFill -Name W -MemberDefinition @'
[DllImport("user32.dll")] public static extern System.IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);
'@
$h = [AariaFill.W]::GetForegroundWindow()
$p = 0; [void][AariaFill.W]::GetWindowThreadProcessId($h, [ref]$p)
$name = (Get-Process -Id $p).ProcessName.ToLower()
"""
_PS_PROBE = _PS_PREFIX + r'Write-Output ("{0} {1}" -f $h.ToInt64(), $name)'
_PS_SEND = (
    _PS_PREFIX
    + r"""
if ($h.ToInt64() -ne [int64]WANT) { Write-Output 'moved'; exit 0 }
(New-Object -ComObject WScript.Shell).SendKeys('KEYS')
Write-Output 'sent'
"""
)


async def _powershell(script: str) -> str | None:
    try:
        proc = await asyncio.create_subprocess_exec(
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return None
    try:
        async with asyncio.timeout(15):
            out, _ = await proc.communicate()
    except TimeoutError:
        proc.kill()
        return None
    return out.decode("utf-8", "replace").strip() if proc.returncode == 0 else None


async def windows_probe() -> tuple[int, str] | None:
    """The window in front: (handle, program name). Never its title or contents."""
    out = await _powershell(_PS_PROBE)
    try:
        h, name = out.split(" ", 1)
        return int(h), name.strip()
    except (AttributeError, ValueError):
        return None


async def windows_send(window: int, keys: str) -> str:
    """Press `keys` in `window` only if it is still in front: sent | moved | failed."""
    if not isinstance(window, int) or not _KEYS_OK.match(keys or ""):
        return "failed"
    # Both values are checked above (a number; key codes without quotes), so
    # they are safe inside the script.
    out = await _powershell(_PS_SEND.replace("WANT", str(window)).replace("KEYS", keys))
    return out if out in ("sent", "moved") else "failed"


# ---------------------------------------------------------------- the tool
@dataclass
class Waiting:
    window: int
    program: str
    until: float


@dataclass
class Filler:
    """One session's autofill: the fill waiting for approval and how to reach Windows."""

    now: callable = time.monotonic
    probe: callable = None
    send: callable = None
    keys: callable = keys_from_env
    platform: str = sys.platform
    pending: Waiting | None = None

    def waiting(self) -> bool:
        if self.pending and self.now() > self.pending.until:
            self.pending = None
        return self.pending is not None

    async def answer(self, kind: str, held: str | None) -> str:
        """The spoken answer. `held` is the client's frames_held reason (or None)."""
        if kind == "cancel":
            had = self.waiting()
            self.pending = None
            return "Okay, I will not fill it." if had else "Nothing was waiting to fill."
        if held == BANKING:
            self.pending = None
            return "That is a banking or payment page. Card numbers, bank details and payments stay with you."
        if kind == "confirm":
            if not self.waiting():
                return "Nothing is waiting for your approval. Ask me to fill your password first."
            w, self.pending = self.pending, None
            if held not in (SIGN_IN, PASSWORD_MANAGER):
                return "The sign-in page is no longer in front. Nothing was filled."
            keys = self.keys()
            if keys is None:
                return f"The {KEYS_ENV} setting is not plain key codes. Nothing was filled."
            result = await (self.send or windows_send)(w.window, keys)
            if result == "sent":
                return "Done. Your password manager filled the sign-in. I did not see the password."
            if result == "moved":
                return "Another window came in front, so I filled nothing. Ask me again."
            return "I could not reach the password manager. Nothing was filled."
        # kind == "fill"
        if not self.platform.startswith("win"):
            return "Password autofill works on Windows only."
        if held not in (SIGN_IN, PASSWORD_MANAGER):
            return "I don't see a sign-in page in front. Open the sign-in page and ask again."
        front = await (self.probe or windows_probe)()
        if front is None:
            return "I could not tell which window is in front. Nothing was filled."
        window, program = front
        if held == SIGN_IN and program not in BROWSERS and not os.environ.get(KEYS_ENV):
            return "The sign-in is not in a browser I know. Set AARIA_AUTOFILL_KEYS for your password manager."
        self.pending = Waiting(window, program, self.now() + CONFIRM_S)
        return (
            "A sign-in page is in front. Click into the email or username box, then say "
            f"yes, fill it, within {int(CONFIRM_S)} seconds. Your password manager fills it; "
            "I never see or type the password."
        )
