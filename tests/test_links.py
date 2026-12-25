"""In-page links: what `validate` accepts must work in the page `build` writes."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from research_buddy.build_md import build_md_html, document_references

_FM = (
    "---\ndoc_format_version: 2\ntitle: T\nversion: '1.0'\ndate: 2026-01-01\n"
    "project: {domain: demo}\n---\n\n"
)


def _content(html: str) -> str:
    return html[html.index('<div id="main">') :]


def _resolved(body: str, target: str) -> str:
    """The element id that `[probe](#target)` points at in the built page."""
    m = re.search(
        r'<a href="#([^"]*)">probe</a>', build_md_html(f"{_FM}{body}\n\n[probe](#{target})\n")
    )
    assert m
    return unquote(m.group(1))


def _assert_all_resolve(body: str) -> None:
    for target in document_references(_FM + body)[0]:
        html = build_md_html(f"{_FM}{body}\n\n[probe](#{target})\n")
        # Exactly once: a duplicate would make the link land on whichever comes first.
        assert _content(html).count(f' id="{_resolved(body, target)}"') == 1, target


def test_h2_slug_leads_to_its_tab() -> None:
    body = "## One\n\nx\n\n## Research Tracker\n\ny"
    assert _resolved(body, "research-tracker") == "tab-hdr-research-tracker"


def test_duplicates_are_numbered_like_gfm_across_tabs() -> None:
    body = "## A\n\n### Notes\n\n## B\n\n### Notes\n\n## Notes\n\nx"
    targets = document_references(_FM + body)[0]
    assert {"notes", "notes-1", "notes-2"} <= targets
    assert _resolved(body, "notes-1") == "notes-1"
    assert _resolved(body, "notes-2").startswith("tab-hdr-notes")


def test_heading_named_like_the_chrome_is_reachable() -> None:
    body = "## A\n\n### Sidebar\n\n## Main\n\nx"
    assert _resolved(body, "sidebar") == "h-sidebar"
    assert _resolved(body, "main") == "tab-hdr-main"


def test_raw_anchor_wins_over_an_h2_slug() -> None:
    assert _resolved('## A\n\n<a id="b"></a>text\n\n## B\n\nx', "b") == "b"


def test_text_above_the_first_tab_leads_to_the_first_tab() -> None:
    assert _resolved("# My Title\n\n## A\n\nx", "my-title") == "tab-hdr-a"


def test_ids_only_shown_as_code_are_not_targets() -> None:
    assert "nope" not in document_references(_FM + '## A\n\n`<a id="nope"></a>`')[0]


def test_heading_sharing_a_raw_id_gets_its_own() -> None:
    html = build_md_html(_FM + '## A\n\n<a id="foo"></a>x\n\n## B\n\n### Foo\n')
    assert html.count('id="foo"') == 1
    assert '<h3 id="foo-2">' in html
    assert 'href="#foo-2" class="sub"' in html


def test_headings_in_cards_do_not_shadow_real_ones() -> None:
    card = "```rb-cards\n- title: c\n  body: '### Setup'\n```"
    html = build_md_html(f"{_FM}## A\n\n{card}\n\n## B\n\n### Setup\n")
    assert "<h3>Setup</h3>" in html
    assert html.count('id="setup"') == 1


def test_raw_id_in_a_tab_label_leads_to_the_tab() -> None:
    body = '## A\n\nx\n\n## <a id="lbl"></a>B\n\ny'
    assert _resolved(body, "lbl").startswith("tab-hdr-")
    assert 'id="lbl"' not in build_md_html(_FM + body)


def test_raw_id_in_a_frontmatter_banner_is_a_target() -> None:
    banner = "banners:\n- {kind: agnostic, title: t, body: '<a id=\"bx\"></a>hi'}\n---\n\n"
    text = _FM.replace("---\n\n", banner) + "## A\n\nx"
    assert "bx" in document_references(text)[0]
    assert 'id="bx"' in build_md_html(text)


@pytest.mark.parametrize(
    "fence",
    ["```rb-banner usage\nitems: 5\n```", "```rb-cards\n- title: 2026-13-45\n```"],
)
def test_malformed_yaml_fences_do_not_crash(fence: str) -> None:
    assert "a" in document_references(f"{_FM}## A\n\n{fence}\n")[0]


_BLOCKS = st.sampled_from(
    [
        "# T", "## A", "## A-1", "## Main", "## Tab A", "### A", "### A", "### Sidebar",
        "### H Sidebar", "### a — b", "### `x` *y*", "### ???", "### Café 日本", "#### A-1",
        "### Tab A", '## <a id="x"></a>L', '<a id="a"></a>', '<div id="z">', "</div>",
        '<a id="sidebar"></a>',
        "```\n## fenced\n```", "> ### quoted", "Setext\n---",
        "```rb-cards\n- title: c\n  body: '### In card'\n```", "text",
    ]
)  # fmt: skip


@settings(max_examples=60, deadline=None)
@given(st.lists(_BLOCKS, min_size=1, max_size=7))
def test_every_accepted_target_exists_in_the_page(blocks: list[str]) -> None:
    body = "\n\n".join(blocks)
    # An author's own duplicate id is ambiguous by construction.
    assume(all(body.count(raw) <= 1 for raw in ('<a id="a">', '<div id="z">')))
    _assert_all_resolve(body)


# ---------------------------------------------------------------------------
# Browser behaviour of script.js
# ---------------------------------------------------------------------------

_IMAGE = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
_FILLER = "\n\n".join(["line"] * 80)
_PAGE = (
    f"{_FM}## First\n\n[to far](#far) [to tab](#second)\n\n{_FILLER}\n\n### Near\n\n{_FILLER}\n\n"
    f"## Second\n\n![pic]({_IMAGE})\n\n{_FILLER}\n\n### Far\n\n{_FILLER}\n"
)


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    """Chromium from RB_CHROMIUM, else the installed Chrome (GitHub runners have it)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        exe = os.environ.get("RB_CHROMIUM")
        try:
            b = (
                p.chromium.launch(executable_path=exe)
                if exe
                else p.chromium.launch(channel="chrome")
            )
        except sync_api.Error:
            if os.environ.get("CI"):
                raise
            pytest.skip("no Chrome; set RB_CHROMIUM to a Chromium binary")
        yield b
        b.close()


@pytest.fixture
def page(browser: Any, tmp_path: Path) -> Iterator[Any]:
    path = tmp_path / "doc.html"
    path.write_text(build_md_html(_PAGE), encoding="utf-8")
    pg = browser.new_page()
    pg.goto(path.as_uri())
    yield pg
    pg.close()


def _active(page: Any) -> str:
    return str(page.locator(".tab-content.active").get_attribute("id"))


def _wait_in_view(page: Any, element_id: str) -> None:
    """Scrolling is smooth, so wait for it to bring the element into view."""
    page.wait_for_function(
        "id => { const t = document.getElementById(id).getBoundingClientRect().top;"
        " return t >= 0 && t < innerHeight; }",
        arg=element_id,
        timeout=5000,
    )


class TestInBrowser:
    def test_click_opens_the_other_tab(self, page: Any) -> None:
        page.click("text=to far")
        assert _active(page) == "tab-second"
        _wait_in_view(page, "far")
        # Same link again, with the hash unchanged.
        page.evaluate("switchBack => document.querySelector(switchBack).click()", ".tab-btn")
        assert _active(page) == "tab-first"
        page.click("text=to far")
        assert _active(page) == "tab-second"

    def test_link_to_a_tab(self, page: Any) -> None:
        page.click("text=to tab")
        assert _active(page) == "tab-second"
        _wait_in_view(page, "tab-hdr-second")

    def test_hash_in_the_address(self, page: Any) -> None:
        url = page.url
        page.goto("about:blank")
        page.goto(url + "#far")
        assert _active(page) == "tab-second"
        _wait_in_view(page, "far")

    def test_back_and_forward(self, page: Any) -> None:
        page.evaluate("location.hash = '#near'")
        page.wait_for_function("location.hash === '#near'")
        page.click("text=to far >> visible=true")
        page.go_back()
        page.wait_for_selector("#tab-first.active")
        _wait_in_view(page, "near")

    def test_reload_keeps_the_tab_picked_after_a_link(self, page: Any) -> None:
        page.click("text=to far")
        page.click(".tab-btn[data-tab=first]")
        page.reload()
        assert _active(page) == "tab-first"

    def test_sidebar_follows_the_scroll(self, page: Any) -> None:
        active = page.locator(".tab-nav.active a.active")
        assert active.get_attribute("href") == "#tab-hdr-first"
        page.evaluate("document.getElementById('near').scrollIntoView()")
        page.wait_for_selector(".tab-nav.active a.active[href='#near']")
        assert active.count() == 1

    def test_embedded_image_displays(self, page: Any) -> None:
        page.click("text=to tab")
        assert page.evaluate("document.querySelector('.content img').naturalWidth") == 1
