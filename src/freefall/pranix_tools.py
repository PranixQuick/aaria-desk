"""Aaria Desk Pranix tools (AD-5): ask about and merge Pranix pull requests,
and check a product's live site, by voice or typing, in English, Telugu or
Hindi. Answers are spoken (`say`).

    which PRs are ready? | PR status | మెర్జ్ కి రెడీ పీఆర్లు ఏవి | कौन से पीआर तैयार हैं
        -> reads every open PR in the Pranix repos with its checks
    is InsureUPI up? | InsureUPI పని చేస్తోందా | InsureUPI चल रहा है?
        -> loads the live site and says if it answered
    merge the EdProSys PR | merge PR 670 | EdProSys PR మెర్జ్ చెయ్యి | EdProSys PR मर्ज करो
        -> checks the PR (every check and status green, no conflicts), reads
           its number and title back, and waits CONFIRM_S for the founder's
           spoken approval: "yes, merge it" | "అవును, మెర్జ్ చెయ్యి" | "हाँ, मर्ज करो".
           It merges only the exact commit it checked (GitHub refuses if
           anything was pushed since). A bare "yes" is not enough.

Founder decision 20 Dec 2026: merging on a spoken approval alone (option B).
Reading needs no key for public data; private repos and merging use
`AARIA_GITHUB_TOKEN` from the laptop's settings, never stored here.
Nothing here types passwords, card or bank numbers, or one-time codes.
"""

from __future__ import annotations

import os
import re
import time
import unicodedata
from dataclasses import dataclass, field

import httpx

GITHUB = "https://api.github.com"
CONFIRM_S = 30.0
TOKEN_ENV = "AARIA_GITHUB_TOKEN"

# Product (as people say it) -> repository.
REPOS: dict[str, str] = {
    "edprosys": "PranixQuick/School-OS",
    "school os": "PranixQuick/School-OS",
    "edgridai": "PranixQuick/EdGridAI",
    "edgrid": "PranixQuick/EdGridAI",
    "insureupi": "PranixQuick/insureupi",
    "easyvenuez": "PranixQuick/easyvenuez",
    "easy venues": "PranixQuick/easyvenuez",
    "quickscanz": "PranixQuick/quickscanz",
    "quick scans": "PranixQuick/quickscanz",
    "quickscans": "PranixQuick/quickscanz",
    "aaria desk": "PranixQuick/aaria-desk",
    "aaria": "PranixQuick/pranix-aaria",
    "agents": "PranixQuick/pranix-agent-engine",
    "gateway": "PranixQuick/pranix-agent-engine",
    "quietkeep": "prashanthrangineni-sketch/quietkeep-",
    "quiet keep": "prashanthrangineni-sketch/quietkeep-",
    "cart2save": "prashanthrangineni-sketch/pranix-witness-ui",
    "cart to save": "prashanthrangineni-sketch/pranix-witness-ui",
    "site": "prashanthrangineni-sketch/pranix-ai-labs",
    "pranix site": "prashanthrangineni-sketch/pranix-ai-labs",
}
SITES: dict[str, str] = {
    "quietkeep": "https://quietkeep.com",
    "cart2save": "https://cart2save.com",
    "edprosys": "https://edprosys.com",
    "edgridai": "https://edgridai.com",
    "insureupi": "https://insureupi.com",
    "quickscanz": "https://quickscanz.com",
    "easyvenuez": "https://easyvenuez.com",
    "pranix": "https://pranixailabs.com",
}
SITE_ALIASES = {
    "quiet keep": "quietkeep",
    "cart to save": "cart2save",
    "edgrid": "edgridai",
    "edgrid ai": "edgridai",
    "quick scans": "quickscanz",
    "quickscans": "quickscanz",
    "easy venues": "easyvenuez",
    "pranix ai labs": "pranix",
}

# ------------------------------------------------------------------ phrases
_STATUS = re.compile(
    r"^(?:which|what|any)\s+(?:prs|pr's|pull\s+requests)\s+(?:are\s+)?(?:ready|green|waiting)(?:\s+to\s+merge)?$"
    r"|^(?:pr|prs|pull\s+request)\s+status$|^are\s+any\s+(?:prs|pull\s+requests)\s+(?:ready|green)$",
    re.I,
)
_STATUS_TE = re.compile(r"(?:మెర్జ్\s*కి\s*)?రెడీ\s*(?:ఉన్న\s*)?(?:పీ\s*ఆర్|పీఆర్)(?:లు|స్)?\s*ఏవి$|(?:పీఆర్|పీ\s*ఆర్)\s*స్టేటస్$")
_STATUS_HI = re.compile(r"^कौन\s*से\s*(?:पीआर|पी\s*आर)\s*(?:तैयार|रेडी)\s*(?:हैं|है)$|^(?:पीआर|पी\s*आर)\s*स्टेटस$")
_UP = re.compile(
    r"^(?:is|check(?:\s+if)?)\s+(?:the\s+)?(.+?)(?:\s+(?:site|website))?(?:\s+is)?\s+(?:up|working|live|running|down)$",
    re.I,
)
_UP_TE = re.compile(r"^(.+?)\s*(?:సైట్\s*)?(?:పని\s*చేస్తోందా|పనిచేస్తోందా|లైవ్\s*లో\s*ఉందా)$")
_UP_HI = re.compile(r"^(.+?)\s*(?:साइट\s*)?(?:चल\s*रहा\s*है|चल\s*रही\s*है|लाइव\s*है)$")
_MERGE = re.compile(
    r"^merge\s+(?:the\s+)?(?:(?P<prod>.+?)\s+)?(?:pr|pull\s+request)(?:\s+(?:number\s+)?#?(?P<num>\d+))?(?:\s+(?:in|of|for)\s+(?P<prod2>.+))?$",
    re.I,
)
_MERGE_TE = re.compile(r"^(?P<prod>.+?)\s*(?:పీఆర్|పీ\s*ఆర్|PR)\s*(?P<num>\d+)?\s*మెర్జ్\s*(?:చెయ్యి|చేయి|చేయండి)$", re.I)
_MERGE_HI = re.compile(r"^(?P<prod>.+?)\s*(?:पीआर|पी\s*आर|PR)\s*(?P<num>\d+)?\s*मर्ज\s*(?:करो|कर\s*दो|कीजिए)$", re.I)
_CONFIRM = re.compile(
    r"^(?:yes|yeah|yep|ok|okay)[,\s]+(?:please\s+)?merge(?:\s+it)?$"
    r"|^అవును[,\s]*మెర్జ్\s*(?:చెయ్యి|చేయి|చేయండి)$"
    r"|^(?:हाँ|हां|हा)[,\s]*मर्ज\s*(?:करो|कर\s*दो|कीजिए)$",
    re.I,
)
_CANCEL = re.compile(r"^(?:no|cancel|stop|don't|do not)(?:\s+merge(?:\s+it)?)?$|^వద్దు$|^नहीं$|^मत\s*करो$", re.I)
_GREETING = re.compile(r"^(?:hey\s+)?(?:aaria|aria|ఆరియా|आरिया)[,\s]+", re.I)


def _clean(text: str) -> str:
    s = unicodedata.normalize("NFC", text or "").replace("\u200c", "").replace("\u200d", "")
    s = _GREETING.sub("", s.strip())
    s = re.sub(r"[.!?।]+$", "", s.strip()).strip()
    return " ".join(s.split())


def _key(name: str) -> str:
    return " ".join((name or "").lower().replace("-", " ").split())


def repo_for(name: str) -> str | None:
    k = _key(name)
    return REPOS.get(k) or REPOS.get(k.replace(" ", ""))


def site_for(name: str) -> tuple[str, str] | None:
    k = _key(name)
    k = SITE_ALIASES.get(k, k)
    k = k if k in SITES else k.replace(" ", "")
    return (k, SITES[k]) if k in SITES else None


@dataclass
class Ask:
    kind: str  # status | up | merge | confirm | cancel
    product: str = ""
    number: int | None = None


def match(text: str, pending: bool = False) -> Ask | None:
    """What this request asks of the Pranix tools, or None. `pending`: a merge
    is waiting for approval, so the approval and cancel phrases count."""
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > 160:
        return None
    s = _clean(text)
    if not s:
        return None
    if pending:
        if _CONFIRM.match(s):
            return Ask("confirm")
        if _CANCEL.match(s):
            return Ask("cancel")
    if _STATUS.match(s) or _STATUS_TE.search(s) or _STATUS_HI.match(s):
        return Ask("status")
    for rx in (_MERGE, _MERGE_TE, _MERGE_HI):
        m = rx.match(s)
        if m:
            g = m.groupdict()
            prod = (g.get("prod") or g.get("prod2") or "").strip()
            num = int(g["num"]) if g.get("num") else None
            if prod and not repo_for(prod):
                return None
            if not prod and num is None:
                return None
            return Ask("merge", product=prod, number=num)
    for rx in (_UP, _UP_TE, _UP_HI):
        m = rx.match(s)
        if m and site_for(m.group(1)):
            return Ask("up", product=m.group(1))
    return None


# ------------------------------------------------------------------ GitHub
@dataclass
class PR:
    repo: str
    number: int
    title: str
    sha: str
    green: bool
    why: str = ""


def _headers(token: str | None) -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


async def pr_state(client: httpx.AsyncClient, repo: str, pr: dict) -> PR:
    """Green = every check run passed (or was skipped), every commit status is
    success (Vercel included), and GitHub says it merges cleanly."""
    sha = pr["head"]["sha"]
    n = pr["number"]
    title = str(pr.get("title", ""))[:120]
    detail = (await client.get(f"{GITHUB}/repos/{repo}/pulls/{n}")).json()
    if detail.get("draft"):
        return PR(repo, n, title, sha, False, "it is a draft")
    state = detail.get("mergeable_state")
    runs = (await client.get(f"{GITHUB}/repos/{repo}/commits/{sha}/check-runs", params={"per_page": 100})).json()
    for r in runs.get("check_runs", []):
        if r.get("status") != "completed":
            return PR(repo, n, title, sha, False, "checks are still running")
        if r.get("conclusion") not in ("success", "skipped", "neutral"):
            return PR(repo, n, title, sha, False, f"the check {r.get('name', '?')} failed")
    statuses = (await client.get(f"{GITHUB}/repos/{repo}/commits/{sha}/status")).json()
    for st in statuses.get("statuses", []):
        if st.get("state") != "success":
            return PR(repo, n, title, sha, False, f"{st.get('context', 'a status')} is {st.get('state')}")
    if state != "clean":
        why = "it has conflicts" if state == "dirty" else f"GitHub says it is not ready ({state})"
        return PR(repo, n, title, sha, False, why)
    return PR(repo, n, title, sha, True)


async def open_prs(client: httpx.AsyncClient, repos: list[str]) -> list[PR]:
    out: list[PR] = []
    for repo in repos:
        r = await client.get(f"{GITHUB}/repos/{repo}/pulls", params={"state": "open", "per_page": 30})
        if r.status_code != 200:
            continue
        for pr in r.json():
            out.append(await pr_state(client, repo, pr))
    return out


def short(repo: str) -> str:
    return repo.split("/")[1]


def status_text(prs: list[PR]) -> str:
    if not prs:
        return "No pull requests are open."
    green = [p for p in prs if p.green]
    parts = []
    if green:
        parts.append(
            f"{len(green)} ready to merge: " + "; ".join(f"{short(p.repo)} #{p.number}, {p.title}" for p in green)
        )
    else:
        parts.append("None are ready to merge yet")
    waiting = [p for p in prs if not p.green]
    if waiting:
        parts.append(
            f"{len(waiting)} not ready: " + "; ".join(f"{short(p.repo)} #{p.number} ({p.why})" for p in waiting[:6])
        )
    return ". ".join(parts) + "."


@dataclass
class Pending:
    repo: str
    number: int
    sha: str
    title: str
    until: float


@dataclass
class Tools:
    """One session's Pranix tools: the HTTP client factory and the merge
    waiting for approval."""

    token: str | None = field(default_factory=lambda: os.environ.get(TOKEN_ENV) or None)
    now: callable = time.monotonic
    client_factory: callable = None
    pending: Pending | None = None

    def client(self) -> httpx.AsyncClient:
        if self.client_factory:
            return self.client_factory(_headers(self.token))
        return httpx.AsyncClient(headers=_headers(self.token), timeout=20.0, follow_redirects=False)

    def waiting(self) -> bool:
        if self.pending and self.now() > self.pending.until:
            self.pending = None
        return self.pending is not None

    async def answer(self, ask: Ask) -> str:
        """The spoken answer. Never raises for network trouble: says it."""
        try:
            return await self._answer(ask)
        except httpx.HTTPError:
            return "I could not reach GitHub just now. Please try again in a minute."

    async def _answer(self, ask: Ask) -> str:
        if ask.kind == "cancel":
            had = self.waiting()
            self.pending = None
            return "Okay, I will not merge it." if had else "Nothing was waiting to merge."
        if ask.kind == "confirm":
            if not self.waiting():
                return "Nothing is waiting for your approval. Ask me to merge a PR first."
            p, self.pending = self.pending, None
            if not self.token:
                return f"I need the {TOKEN_ENV} setting to merge. Nothing was merged."
            async with self.client() as c:
                r = await c.put(
                    f"{GITHUB}/repos/{p.repo}/pulls/{p.number}/merge",
                    json={"sha": p.sha, "merge_method": "merge"},
                )
            if r.status_code == 200 and r.json().get("merged"):
                return f"Merged {short(p.repo)} pull request {p.number}."
            if r.status_code == 409:
                return f"Not merged: {short(p.repo)} #{p.number} changed since I checked it. Ask me again."
            return f"GitHub did not merge {short(p.repo)} #{p.number} (code {r.status_code}). Nothing changed."
        if ask.kind == "up":
            name, url = site_for(ask.product)
            async with self.client() as c:
                try:
                    r = await c.get(url, follow_redirects=True)
                except httpx.HTTPError:
                    return f"{name} did not answer at {url}."
            return f"{name} is up." if r.status_code < 400 else f"{name} answered with error {r.status_code}."
        repos = sorted(set(REPOS.values()))
        if ask.kind == "status":
            async with self.client() as c:
                return status_text(await open_prs(c, repos))
        # merge: find the one PR meant
        targets = [repo_for(ask.product)] if ask.product else repos
        async with self.client() as c:
            prs = await open_prs(c, targets)
        if ask.number is not None:
            prs = [p for p in prs if p.number == ask.number]
        if not prs:
            where = f" in {short(targets[0])}" if ask.product else ""
            return f"I found no open pull request{f' number {ask.number}' if ask.number else ''}{where}."
        if len(prs) > 1:
            listed = "; ".join(f"{short(p.repo)} #{p.number}" for p in prs[:5])
            return f"There are {len(prs)} open pull requests: {listed}. Tell me the number."
        p = prs[0]
        if not p.green:
            return f"{short(p.repo)} #{p.number} is not ready to merge: {p.why}."
        self.pending = Pending(p.repo, p.number, p.sha, p.title, self.now() + CONFIRM_S)
        return (
            f"{short(p.repo)} pull request {p.number}, {p.title}, is all green with no conflicts. "
            f"Say yes, merge it, within {int(CONFIRM_S)} seconds."
        )
