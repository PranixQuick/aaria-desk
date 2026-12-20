"""Aaria Desk instant Pranix commands (AD-6): fixed pages in en/te/hi, no model call."""

from __future__ import annotations

import pytest

from freefall import instant, pranix_shortcuts as ps


@pytest.mark.parametrize(
    "said",
    [
        "check my PRs",
        "Show my pull requests.",
        "open my PRs",
        "my open pull requests",
        "any PRs to merge?",
        "Hey Aaria, check my PRs",
        "నా పీఆర్లు చూపించు",
        "నా పుల్ రిక్వెస్ట్‌లు చూపించు",
        "मेरे पीआर दिखाओ",
    ],
)
def test_my_prs(said):
    assert ps.match(said) == ps.PRS_URL
    assert instant.match(said) == instant.Intent("open", text=ps.PRS_URL)


@pytest.mark.parametrize(
    "said,url",
    [
        ("open QuickScanZ", "https://quickscanz.com"),
        ("open quick scans", "https://quickscanz.com"),
        ("go to the EdProSys website", "https://edprosys.com"),
        ("open Cart2Save", "https://cart2save.com"),
        ("open EdGrid AI", "https://edgridai.com"),
        ("open InsureUPI dashboard", "https://insureupi.com"),
        ("open QuietKeep", "https://quietkeep.com"),
        ("open easy venues", "https://easyvenuez.com"),
        ("open Pranix AI Labs", "https://pranixailabs.com"),
        ("open Play Console", "https://play.google.com/console"),
        ("open Supabase", "https://supabase.com/dashboard"),
        ("QuickScanZ తెరువు", "https://quickscanz.com"),
        ("EdProSys వెబ్‌సైట్ ఓపెన్ చెయ్యి", "https://edprosys.com"),
        ("InsureUPI खोलो", "https://insureupi.com"),
        ("Play Console खोलिए", "https://play.google.com/console"),
    ],
)
def test_open_a_pranix_page(said, url):
    assert ps.match(said) == url
    assert instant.match(said) == instant.Intent("open", text=url)


@pytest.mark.parametrize(
    "said",
    [
        "open Notes",
        "open the QuickScanZ compare page and add a TV",
        "check my email",
        "show my pull requests from last week",
        "open my PRs and merge them",
        "quickscanz",
        "",
    ],
)
def test_anything_else_is_not_a_pranix_shortcut(said):
    assert ps.match(said) is None


def test_other_instant_commands_still_work():
    assert instant.match("open Notes") == instant.Intent("open", text="Notes")
    assert instant.match("scroll down") is not None
    assert instant.match("open the QuickScanZ compare page and add a TV") is None


def test_every_page_is_fixed_https():
    for url in [ps.PRS_URL, *ps.PLACES.values()]:
        assert url.startswith("https://") and " " not in url
