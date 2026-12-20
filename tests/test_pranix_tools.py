"""Aaria Desk Pranix tools (AD-5): PR status, site checks, merge on spoken approval."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from freefall import pranix_tools as pt


# ----------------------------------------------------------------- phrases
@pytest.mark.parametrize(
    "said",
    [
        "which PRs are ready?",
        "PR status",
        "any PRs green",
        "Hey Aaria, which pull requests are ready to merge",
        "మెర్జ్ కి రెడీ ఉన్న పీఆర్లు ఏవి",
        "कौन से पीआर तैयार हैं",
    ],
)
def test_status_phrases(said):
    assert pt.match(said) == pt.Ask("status")


@pytest.mark.parametrize(
    "said,prod,num",
    [
        ("merge the EdProSys PR", "EdProSys", None),
        ("merge PR 670", "", 670),
        ("merge pull request #312 in quickscanz", "quickscanz", 312),
        ("merge the QuickScanZ PR 315", "QuickScanZ", 315),
        ("EdProSys PR మెర్జ్ చెయ్యి", "EdProSys", None),
        ("InsureUPI PR 277 मर्ज करो", "InsureUPI", 277),
    ],
)
def test_merge_phrases(said, prod, num):
    assert pt.match(said) == pt.Ask("merge", product=prod, number=num)


def test_a_bare_yes_never_approves_and_approval_counts_only_while_waiting():
    assert pt.match("yes") is None and pt.match("yes", pending=True) is None
    for said in ["yes, merge it", "Yes merge", "అవును, మెర్జ్ చెయ్యి", "हाँ, मर्ज करो"]:
        assert pt.match(said, pending=True) == pt.Ask("confirm"), said
        assert pt.match(said) is None, "no approval without a merge waiting"
    assert pt.match("cancel", pending=True) == pt.Ask("cancel")


@pytest.mark.parametrize(
    "said", ["is InsureUPI up", "check if QuickScanZ site is working", "InsureUPI పని చేస్తోందా", "EdProSys चल रहा है"]
)
def test_site_phrases(said):
    assert pt.match(said).kind == "up"


@pytest.mark.parametrize(
    "said", ["merge these two folders", "merge the cells in Excel", "is it up", "check my email", "open QuickScanZ", ""]
)
def test_other_requests_are_not_pranix_tools(said):
    assert pt.match(said) is None


# ----------------------------------------------------------------- GitHub fake
class FakeGitHub:
    def __init__(self, prs, runs=None, statuses=None, state="clean", merge_code=200):
        self.prs, self.runs, self.statuses, self.state, self.merge_code = (
            prs,
            runs or {},
            statuses or {},
            state,
            merge_code,
        )
        self.merged = []
        self.auth = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.auth.append(req.headers.get("authorization"))
        path = req.url.path
        parts = path.strip("/").split("/")
        if path.endswith("/pulls") and req.method == "GET":
            repo = "/".join(parts[1:3])
            return httpx.Response(200, json=self.prs.get(repo, []))
        if "/pulls/" in path and path.endswith("/merge"):
            self.merged.append((path, json.loads(req.content)))
            return httpx.Response(self.merge_code, json={"merged": self.merge_code == 200})
        if "/pulls/" in path:
            return httpx.Response(200, json={"mergeable_state": self.state, "draft": False})
        if path.endswith("/check-runs"):
            return httpx.Response(
                200,
                json={
                    "check_runs": self.runs.get(
                        parts[4], [{"status": "completed", "conclusion": "success", "name": "ci"}]
                    )
                },
            )
        if path.endswith("/status"):
            return httpx.Response(
                200, json={"statuses": self.statuses.get(parts[4], [{"state": "success", "context": "Vercel"}])}
            )
        return httpx.Response(200, text="ok")


def tools(fake, token="t", clock=None):
    t = pt.Tools(
        token=token, client_factory=lambda h: httpx.AsyncClient(headers=h, transport=httpx.MockTransport(fake.handler))
    )
    if clock:
        t.now = clock
    return t


def pr(n, title="Fix", sha="abc"):
    return {"number": n, "title": title, "head": {"sha": sha}}


def run(coro):
    return asyncio.run(coro)


def test_status_reads_green_and_not_ready_prs():
    fake = FakeGitHub(
        {
            "PranixQuick/School-OS": [pr(670, "Checklist ticks itself", "s1")],
            "PranixQuick/quickscanz": [pr(316, "Tap fix", "s2")],
        },
        runs={"s2": [{"status": "in_progress", "name": "ci"}]},
    )
    say = run(tools(fake).answer(pt.Ask("status")))
    assert "1 ready to merge: School-OS #670, Checklist ticks itself" in say
    assert "quickscanz #316 (checks are still running)" in say


def test_merge_waits_for_spoken_approval_then_merges_exactly_that_commit():
    fake = FakeGitHub({"PranixQuick/School-OS": [pr(670, "Checklist", "s1")]})
    clock = iter([0.0, 1.0, 5.0, 5.0]).__next__
    t = tools(fake, clock=clock)
    say = run(t.answer(pt.Ask("merge", product="EdProSys")))
    assert "School-OS pull request 670, Checklist, is all green" in say and "Say yes, merge it" in say
    assert fake.merged == [], "nothing merges before the approval"
    assert t.waiting()
    done = run(t.answer(pt.Ask("confirm")))
    assert done == "Merged School-OS pull request 670."
    assert fake.merged == [("/repos/PranixQuick/School-OS/pulls/670/merge", {"sha": "s1", "merge_method": "merge"})]
    assert not t.waiting()


def test_approval_expires():
    fake = FakeGitHub({"PranixQuick/School-OS": [pr(670)]})
    times = iter([0.0, 31.0, 31.0])
    t = tools(fake, clock=lambda: next(times))
    run(t.answer(pt.Ask("merge", product="EdProSys")))
    assert not t.waiting()
    assert "Nothing is waiting" in run(t.answer(pt.Ask("confirm")))
    assert fake.merged == []


@pytest.mark.parametrize(
    "kw,why",
    [
        (
            {"runs": {"abc": [{"status": "completed", "conclusion": "failure", "name": "rust-windows"}]}},
            "rust-windows failed",
        ),
        ({"statuses": {"abc": [{"state": "failure", "context": "Vercel"}]}}, "Vercel is failure"),
        ({"state": "dirty"}, "conflicts"),
    ],
)
def test_never_offers_a_pr_that_is_not_green(kw, why):
    fake = FakeGitHub({"PranixQuick/School-OS": [pr(670)]}, **kw)
    t = tools(fake)
    say = run(t.answer(pt.Ask("merge", product="EdProSys")))
    assert "not ready to merge" in say and why in say and not t.waiting()


def test_a_push_after_the_check_stops_the_merge():
    fake = FakeGitHub({"PranixQuick/School-OS": [pr(670)]}, merge_code=409)
    t = tools(fake)
    run(t.answer(pt.Ask("merge", product="EdProSys")))
    assert "changed since I checked it" in run(t.answer(pt.Ask("confirm")))


def test_several_open_prs_ask_for_the_number_and_cancel_works():
    fake = FakeGitHub({"PranixQuick/School-OS": [pr(670), pr(671)]})
    t = tools(fake)
    assert "Tell me the number" in run(t.answer(pt.Ask("merge", product="EdProSys")))
    assert "pull request 671" in run(t.answer(pt.Ask("merge", product="EdProSys", number=671)))
    assert "will not merge" in run(t.answer(pt.Ask("cancel")))
    assert fake.merged == []


def test_merging_needs_the_token():
    fake = FakeGitHub({"PranixQuick/School-OS": [pr(670)]})
    t = tools(fake, token=None)
    run(t.answer(pt.Ask("merge", product="EdProSys")))
    assert "AARIA_GITHUB_TOKEN" in run(t.answer(pt.Ask("confirm"))) and fake.merged == []
    assert fake.auth and all(a is None for a in fake.auth)


def test_site_check():
    fake = FakeGitHub({})
    assert run(tools(fake).answer(pt.Ask("up", product="InsureUPI"))) == "insureupi is up."


def test_network_trouble_is_said_not_raised():
    def boom(req):
        raise httpx.ConnectError("down")

    t = pt.Tools(token="t", client_factory=lambda h: httpx.AsyncClient(transport=httpx.MockTransport(boom)))
    assert "could not reach GitHub" in run(t.answer(pt.Ask("status")))


def test_the_session_answers_by_voice_and_a_merge_needs_the_spoken_approval():
    from freefall.config import Config
    from freefall.server.session import Session

    class WS:
        def __init__(self):
            self.sent = []

        async def send(self, data):
            self.sent.append(json.loads(data))

    async def go():
        ws = WS()
        s = Session(Config(provider="fake:demo", decider="local"), ws=ws)
        fake = FakeGitHub({"PranixQuick/School-OS": [pr(670, "Checklist", "s1")]})
        s.pranix = tools(fake)
        said = lambda: [e["data"]["text"] for e in ws.sent if e["type"] == "say"]  # noqa: E731
        try:
            await s.start("merge the EdProSys PR", user=True)
            await s.job
            assert "Say yes, merge it" in said()[-1] and fake.merged == []
            # "yes, merge it" is a merge approval only while one is waiting
            await s.start("yes, merge it", user=True)
            await s.job
            assert said()[-1] == "Merged School-OS pull request 670." and len(fake.merged) == 1
            # an MCP client or the model (user=False) can never reach the tools
            n = len(said())
            # (it goes to the planner instead, which here has no screen and fails)
            await s.start("merge PR 670", user=False)
            await asyncio.gather(s.job, return_exceptions=True)
            assert len(said()) == n and len(fake.merged) == 1
        finally:
            await s.close()

    asyncio.run(go())
