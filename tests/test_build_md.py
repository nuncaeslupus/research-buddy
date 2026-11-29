"""Tests for `research_buddy.build_md` — v2 MD → HTML using the shared chrome."""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path

import pytest

from research_buddy.build_md import (
    _dedupe_heading_ids,
    _md_renderer,
    _process_headings,
    build_md_html,
    split_into_tabs,
)
from research_buddy.chrome import BuildState

_FM = """\
---
doc_format_version: 2
research_buddy_version: "1.4.0"
version: "1.0"
date: "2026-05-07"
file_name: "demo"
title: "Demo Project"
language:
  code: en
  label: English
project:
  domain: "demo"
ui_strings:
  status_open: OPEN
  status_done: "Done"
  status_wip: "WIP"
---
"""


def _doc(body: str) -> str:
    return _FM + "\n" + body


class TestBodySplit:
    def test_h2_splits_into_tabs(self) -> None:
        body = "## Tab A\n\nbody A\n\n## Tab B\n\nbody B\n"
        tabs = split_into_tabs(body)
        labels = [t[0] for t in tabs]
        assert labels == ["Tab A", "Tab B"]
        assert "body A" in tabs[0][1]
        assert "body B" in tabs[1][1]

    def test_content_before_first_h2_dropped(self) -> None:
        body = "preamble\n\n## Tab A\n\nbody A\n"
        tabs = split_into_tabs(body)
        assert len(tabs) == 1
        assert "preamble" not in tabs[0][1]

    def test_h2_inside_fenced_code_ignored(self) -> None:
        body = "## Real Tab\n\n```\n## Not a tab\n```\n\nstill in tab\n"
        tabs = split_into_tabs(body)
        assert len(tabs) == 1
        assert tabs[0][0] == "Real Tab"
        assert "## Not a tab" in tabs[0][1]

    def test_no_h2_returns_empty(self) -> None:
        assert split_into_tabs("just a paragraph\n") == []


class TestNavExtraction:
    def test_h3_and_h4_collected(self) -> None:
        tokens = _md_renderer().parse("### Section One\n\ntext\n\n#### Sub\n")
        entries = _process_headings(tokens, "1")
        assert [e["level"] for e in entries] == [3, 4]
        assert [e["title"] for e in entries] == ["Section One", "Sub"]

    def test_h2_not_collected(self) -> None:
        # H2s become tab labels; sidebar nav only carries H3+.
        tokens = _md_renderer().parse("## Nope\n\n### Yes\n")
        assert [e["title"] for e in _process_headings(tokens, "1")] == ["Yes"]

    def test_anchor_ids_present(self) -> None:
        tokens = _md_renderer().parse("### Hello World\n")
        assert _process_headings(tokens, "1")[0]["id"] == "hello-world"

    def test_numbering_per_tab(self) -> None:
        tokens = _md_renderer().parse("### A\n\n### B\n\n#### B1\n\n#### B2\n\n### C\n")
        entries = _process_headings(tokens, "2")
        assert [e["num"] for e in entries] == ["2.1", "2.2", "2.2.1", "2.2.2", "2.3"]

    def test_h4_before_h3_left_unnumbered(self) -> None:
        tokens = _md_renderer().parse("#### Orphan\n\n### Real\n")
        entries = _process_headings(tokens, "1")
        assert entries[0]["num"] == ""
        assert entries[1]["num"] == "1.1"

    def test_numbering_injected_into_inline_html(self) -> None:
        tokens = _md_renderer().parse("### Domain\n\ntext\n")
        _process_headings(tokens, "1")
        # Find the inline token that follows heading_open
        for i, tok in enumerate(tokens):
            if tok.type == "heading_open" and tok.tag == "h3":
                inline = tokens[i + 1]
                assert inline.children
                assert inline.children[0].type == "html_inline"
                assert '<span class="num">1.1</span>' in inline.children[0].content
                break


class TestHeadingIDDedup:
    """Heading IDs must be globally unique across tabs — the anchors plugin
    restarts its slug set per parse(), so without dedup two identical H3s in
    different tabs would both get id="domain" and the first would swallow
    every cross-link."""

    def test_dedupe_assigns_suffixed_ids(self) -> None:
        md = _md_renderer()
        tokens_a = md.parse("### Domain\n")
        tokens_b = md.parse("### Domain\n")
        state = BuildState()
        _dedupe_heading_ids(tokens_a, state)
        _dedupe_heading_ids(tokens_b, state)
        id_a = next(t.attrs["id"] for t in tokens_a if t.type == "heading_open")
        id_b = next(t.attrs["id"] for t in tokens_b if t.type == "heading_open")
        assert id_a == "domain"
        assert id_b == "domain-2"

    def test_repeated_headings_in_full_build_have_unique_ids(self) -> None:
        body = "## Tab A\n\n### Domain\n\nfirst\n\n## Tab B\n\n### Domain\n\nsecond\n"
        html = build_md_html(_doc(body))
        # Auto-numbering injects `<span class="num">N.M</span>` before the
        # title text, so match flexibly between the id and the literal title.
        ids = re.findall(r'<h3 id="([^"]+)">[^<]*<span[^>]*>[^<]*</span>\s*Domain</h3>', html)
        assert len(ids) == 2
        assert len(set(ids)) == 2, f"heading IDs collided: {ids}"


class TestRenderedHTML:
    def test_gfm_table_renders(self) -> None:
        html = build_md_html(_doc("## Tab\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"))
        assert '<div class="table-wrap">' in html
        assert "<table" in html
        assert "<th>A</th>" in html
        # Token columns (single-char cells, no spaces) get `nw` for nowrap.
        assert ">1</td>" in html
        assert ">2</td>" in html

    def test_raw_html_preserved(self) -> None:
        html = build_md_html(_doc('## Tab\n\n<a id="my-target"></a>\n\nbody\n'))
        assert '<a id="my-target"></a>' in html

    def test_html_comments_preserved(self) -> None:
        # Anchor markers (HTML comments) must survive — the validator looks
        # for them, and reading the rendered source view should match the MD.
        html = build_md_html(_doc("## Tab\n\n<!-- @anchor: foo -->\nbody\n<!-- @end: foo -->\n"))
        assert "<!-- @anchor: foo -->" in html
        assert "<!-- @end: foo -->" in html

    def test_fenced_code_class_for_hljs(self) -> None:
        html = build_md_html(_doc("## Tab\n\n```python\nprint('hi')\n```\n"))
        # markdown-it produces `class="language-python"` which hljs reads.
        assert "language-python" in html


class TestChromeIntegration:
    def test_includes_tab_bar_and_sidebar(self) -> None:
        html = build_md_html(_doc("## A\n\nx\n\n## B\n\ny\n"))
        assert '<div id="tab-bar">' in html
        assert '<div id="sidebar">' in html
        assert '<div id="layout">' in html
        assert '<div id="main">' in html

    def test_includes_theme_toggle_and_fouc_bootstrap(self) -> None:
        html = build_md_html(_doc("## A\n\nx\n"))
        assert 'id="theme-toggle"' in html
        assert "rb-theme" in html  # FOUC-prevention script reads this key

    def test_hljs_assets_inlined(self) -> None:
        html = build_md_html(_doc("## A\n\nx\n"))
        assert "hljs.highlightAll" in html

    def test_rb_footer_inlined(self) -> None:
        html = build_md_html(_doc("## A\n\nx\n"))
        assert "rb-powered-by" in html

    def test_tabs_inject_uses_unique_ids(self) -> None:
        # script.js has a /*TABS_INJECT*/ marker that must be replaced with
        # the JSON list of tab IDs the JS uses for switching.
        html = build_md_html(_doc("## A\n\nx\n\n## B\n\ny\n"))
        m = re.search(r"/\*TABS_INJECT\*/(\[.*?\])/\*END_INJECT\*/", html)
        assert m, "TABS_INJECT marker not replaced"
        ids = m.group(1)
        assert '"a"' in ids
        assert '"b"' in ids

    def test_doc_title_from_frontmatter(self) -> None:
        html = build_md_html(_doc("## A\n\nx\n"))
        assert "<title>Demo Project — v1.0</title>" in html

    def test_lang_attribute_from_frontmatter(self) -> None:
        html = build_md_html(_doc("## A\n\nx\n"))
        assert '<html lang="en">' in html

    def test_no_h2_falls_back_to_single_tab(self) -> None:
        # Defensive: a doc with no H2 must still render (single tab)
        # rather than producing an empty page.
        html = build_md_html(_doc("just a paragraph\n"))
        assert '<div id="tab-bar">' in html
        assert "just a paragraph" in html


class TestStarterRender:
    def test_bundled_starter_md_renders_without_framework(self) -> None:
        path = Path(str(resources.files("research_buddy") / "starter.md"))
        html = build_md_html(path.read_text(encoding="utf-8"))
        # Default mode strips the framework — the example should look like
        # the JSON-built starter.html, which never renders agent_guidelines.
        assert "Framework (Core)" not in html
        assert "Framework (Reference)" not in html
        # Project-content tabs do remain:
        assert "Project Specification" in html
        assert "Open Research Queue" in html
        assert '<div id="tab-bar">' in html
        assert '<div id="sidebar">' in html

    def test_starter_md_with_keep_framework(self) -> None:
        path = Path(str(resources.files("research_buddy") / "starter.md"))
        html = build_md_html(path.read_text(encoding="utf-8"), keep_framework=True)
        # Agent-facing view: framework tabs should be present.
        assert "Framework (Core)" in html
        assert "Framework (Reference)" in html


class TestThemeOverride:
    def test_theme_css_appended(self) -> None:
        html = build_md_html(_doc("## A\n\nx\n"), theme_css="/* CUSTOM */ body{color:red}")
        assert "/* CUSTOM */" in html
        assert "body{color:red}" in html

    def test_theme_css_style_close_neutralized(self) -> None:
        # A literal </style> in theme CSS must not break out of the <style> block.
        html = build_md_html(
            _doc("## A\n\nx\n"),
            theme_css="body{}</style><script>alert(1)</script>",
        )
        assert "</style><script>" not in html
        assert r"<\/style>" in html


class TestBuildSafety:
    def test_tab_label_double_quote_escaped(self) -> None:
        html = build_md_html(_doc('## Tab With "Quotes"\n\nbody\n'))
        # The raw double-quote must be escaped inside the data-tab-label attribute.
        assert 'data-tab-label="Tab With "Quotes""' not in html
        assert 'data-tab-label="Tab With &quot;Quotes&quot;"' in html

    def test_multiparagraph_usage_item_has_no_nested_p(self) -> None:
        body = '## A\n\n```rb-banner usage\ntitle: Use\nitems:\n  - "One.\\n\\nTwo."\n```\n'
        html = build_md_html(_doc(body))
        # The <li> must not contain <p> children (invalid nesting).
        assert "<li><p>" not in html
        assert "<br><br>" in html


class TestBuildSanitization:
    """End-to-end: agent-authored active content is neutralized in the built HTML
    while the documented Element catalog survives. (Unit-level coverage of the
    sanitizer itself lives in test_sanitize_html.py.)"""

    def test_body_script_neutralized(self) -> None:
        html = build_md_html(_doc("## Tab\n\nbefore\n\n<script>alert('xss')</script>\n\nafter\n"))
        assert "<script>alert('xss')</script>" not in html
        assert "alert('xss')" not in html
        assert "before" in html and "after" in html  # surrounding prose intact

    def test_body_event_handler_neutralized(self) -> None:
        # Quoted attrs so markdown-it passes the tag through as raw HTML (the
        # path that reaches the sanitizer); the handler is then stripped.
        html = build_md_html(_doc('## Tab\n\n<img src="x" onerror="alert(\'xss\')">\n'))
        assert "onerror" not in html
        assert "alert('xss')" not in html

    def test_body_javascript_uri_neutralized(self) -> None:
        html = build_md_html(_doc('## Tab\n\n<a href="javascript:alert(1)">x</a>\n'))
        assert "javascript:alert(1)" not in html

    def test_frontmatter_title_breakout_escaped(self) -> None:
        fm = _FM.replace('title: "Demo Project"', 'title: "</title><script>alert(1)</script>"')
        html = build_md_html(fm + "\n## Tab\n\nbody\n")
        # The payload must not survive as an executable <script>; it is escaped
        # into the <title> text instead.
        assert "<script>alert(1)</script>" not in html
        assert "&lt;script&gt;alert(1)" in html

    @pytest.mark.parametrize(
        "pattern",
        [
            r'^title: "Demo Project"',
            r"^version: .*",
            r"^date: .*",
            r"^research_buddy_version: .*",
            r"^  code: en",
        ],
    )
    @pytest.mark.parametrize(
        "payload",
        [
            "</title><script>alert(1)</script>",
            '"><img src=x onerror=alert(1)><script>alert(1)</script>',
        ],
    )
    def test_frontmatter_scalars_escaped_in_chrome(self, pattern: str, payload: str) -> None:
        key = pattern.lstrip("^").split(":")[0]
        value = f"'{payload}'"
        fm = re.sub(pattern, f"{key}: {value}", _FM, count=1, flags=re.M)
        html = build_md_html(fm + "\n## Tab\n\nbody\n")
        assert "<script>alert(1)" not in html
        assert "<img src=x" not in html

    def test_tab_label_injection_neutralized(self) -> None:
        # An H2 label is rendered (html=True) and reused across the chrome; a
        # script payload in it must not survive as a live <script>. (The label
        # text still appears, inertly escaped, in data-tab-label and the slug.)
        html = build_md_html(_doc("## Tab <script>alert('xss')</script>\n\nbody\n"))
        assert "<script>alert('xss')</script>" not in html
        assert "alert('xss')" not in html

    def test_legitimate_svg_survives_build(self) -> None:
        svg = (
            '<svg viewBox="0 0 10 10">'
            '<circle cx="5" cy="5" r="4" fill="currentColor"></circle></svg>'
        )
        html = build_md_html(_doc(f"## Tab\n\n{svg}\n"))
        assert "<svg" in html and "<circle" in html
        assert 'fill="currentColor"' in html

    def test_status_chip_survives_build(self) -> None:
        html = build_md_html(_doc('## Tab\n\nResult: <span class="rb-flag">CHECK</span>\n'))
        assert 'class="rb-flag"' in html
        assert ">CHECK</span>" in html


class TestBuildMdCli:
    """Integration: `research-buddy build foo.md` dispatches through cmd_build."""

    def test_build_md_via_main(self, tmp_path: Path) -> None:
        from research_buddy.main import perform_build_md

        # Without a framework block, the validator expects {file_name}_v{version}.md
        # (no -source suffix). The source-suffixed name is for files that
        # carry the framework — covered by test_build_md_starter_source below.
        src = tmp_path / "demo_v1.0.md"
        src.write_text(_doc("## Tab\n\nbody\n"), encoding="utf-8")
        rc = perform_build_md(src, tmp_path, no_versioning=True)
        assert rc == 0
        out = tmp_path / "demo.html"
        assert out.exists()
        assert "<title>Demo Project" in out.read_text(encoding="utf-8")

    def test_build_md_versioned_writes_to_versions_dir(self, tmp_path: Path) -> None:
        from research_buddy.main import perform_build_md

        (tmp_path / "versions").mkdir()
        src = tmp_path / "demo_v1.0.md"
        src.write_text(_doc("## Tab\n\nbody\n"), encoding="utf-8")
        rc = perform_build_md(src, tmp_path)
        assert rc == 0
        assert (tmp_path / "versions" / "demo_v1.0.html").exists()
        assert (tmp_path / "demo.html").exists()

    def test_build_md_returns_1_on_validation_error(self, tmp_path: Path) -> None:
        from research_buddy.main import perform_build_md

        # project mode + null required field → real validation error
        project_null_ver = _FM.replace('version: "1.0"', "version: null")
        src = tmp_path / "demo_v1.0.md"
        src.write_text(project_null_ver + "\n## A\n", encoding="utf-8")
        rc = perform_build_md(src, tmp_path, no_versioning=True)
        assert rc == 1
        # P0-3: the render is gated — no HTML is written when there are errors.
        assert not (tmp_path / "demo.html").exists()

    def test_frontmatter_theme_css_loaded(self, tmp_path: Path) -> None:
        from research_buddy.main import perform_build_md

        # frontmatter `theme_css: my-theme.css` resolves relative to the
        # source file. Wins over the conventional `project_root/theme.css`
        # but loses to an explicit `--theme` CLI flag.
        (tmp_path / "my-theme.css").write_text("/* THEMED */ body{color:lime}", encoding="utf-8")
        fm_with_theme = _FM.replace(
            'title: "Demo Project"',
            'title: "Demo Project"\ntheme_css: "my-theme.css"',
        )
        src = tmp_path / "demo_v1.0.md"
        src.write_text(fm_with_theme + "\n## Tab\n\nbody\n", encoding="utf-8")
        rc = perform_build_md(src, tmp_path, no_versioning=True)
        assert rc == 0
        html = (tmp_path / "demo.html").read_text(encoding="utf-8")
        assert "/* THEMED */" in html
        assert "body{color:lime}" in html

    def test_missing_explicit_theme_is_an_error(self, tmp_path: Path) -> None:
        from research_buddy.main import perform_build_md

        src = tmp_path / "demo_v1.0.md"
        src.write_text(_doc("## Tab\n\nbody\n"), encoding="utf-8")
        rc = perform_build_md(src, tmp_path, theme=str(tmp_path / "typo.css"), no_versioning=True)
        assert rc == 1
        assert not (tmp_path / "demo.html").exists()

    def test_interrupted_write_leaves_no_partial_html(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from research_buddy.main import perform_build_md

        src = tmp_path / "demo_v1.0.md"
        src.write_text(_doc("## Tab\n\nbody\n"), encoding="utf-8")

        def boom(self: Path, target: object) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(Path, "replace", boom)
        with pytest.raises(OSError):
            perform_build_md(src, tmp_path, no_versioning=True)
        assert not (tmp_path / "demo.html").exists()
        assert not list(tmp_path.glob("*.tmp"))


_FM_ES = _FM.replace("code: en", "code: es").replace("label: English", "label: Español")


class TestHeadingLocalization:
    """Framework section headings display in the document's language while their
    slugs/ids stay English so cross-links never break."""

    def test_tab_label_localized_with_english_slug(self) -> None:
        html = build_md_html(_FM_ES + "\n## Open Research Queue\n\nbody\n")
        # slug/ids stay English (load-bearing for cross-links and the JS tab map)
        assert 'data-tab="open-research-queue"' in html
        assert 'id="tab-open-research-queue"' in html
        # displayed text is Spanish
        assert "Cola de investigación" in html
        # the English heading no longer appears as visible element text
        assert ">Open Research Queue<" not in html

    def test_h3_localized_with_english_id(self) -> None:
        body = "## Project Specification\n\n### Source tiers\n\nbody\n"
        html = build_md_html(_FM_ES + "\n" + body)
        assert 'id="source-tiers"' in html  # slug preserved
        assert "Niveles de fuentes" in html  # displayed text localized
        assert ">Source tiers<" not in html

    def test_html_lang_attribute_set(self) -> None:
        html = build_md_html(_FM_ES + "\n## Open Research Queue\n\nbody\n")
        assert 'lang="es"' in html

    def test_english_doc_not_translated(self) -> None:
        html = build_md_html(_doc("## Open Research Queue\n\nbody\n"))
        assert ">Open Research Queue<" in html
        assert "Cola de investigación" not in html

    def test_frontmatter_override_wins(self) -> None:
        fm = _FM_ES.replace(
            "project:\n",
            "section_labels:\n  Open Research Queue: Cola personalizada\nproject:\n",
        )
        html = build_md_html(fm + "\n## Open Research Queue\n\nbody\n")
        assert "Cola personalizada" in html
        assert "Cola de investigación" not in html

    def test_non_framework_heading_untouched(self) -> None:
        html = build_md_html(_FM_ES + "\n## Mi Apartado\n\n### Detalle propio\n\nbody\n")
        assert "Mi Apartado" in html
        assert "Detalle propio" in html


@pytest.fixture(autouse=True)
def _clear_md_renderer_cache() -> None:
    """The markdown-it renderer is module-cached. Tests don't share token state,
    but flushing the cache between modules avoids state-bleed surprises if a
    future test poked at the renderer's instance state."""
    from research_buddy.build_md import _md_renderer

    _md_renderer.cache_clear()


class TestFooterAndCsp:
    def test_footer_version_is_html_escaped(self) -> None:
        fm = _FM.replace(
            'research_buddy_version: "1.4.0"',
            'research_buddy_version: "<img src=x onerror=alert(1)>"',
        )
        html = build_md_html(fm + "\n## Tab\n\nbody\n")
        assert "<img src=x onerror" not in html
        assert "&lt;img src=x onerror=alert(1)&gt;" in html

    def test_csp_blocks_remote_loads(self) -> None:
        html = build_md_html(_doc("## Tab\n\nbody\n"))
        assert "Content-Security-Policy" in html
        assert "img-src data:" in html
        assert "default-src 'none'" in html


class TestStableHtmlHighestVersion:
    def test_stable_points_at_numerically_highest_version(self, tmp_path: Path) -> None:
        import argparse

        from research_buddy.commands.build import cmd_build

        paths = []
        for v in ("1.10", "1.9"):  # given highest-first: last-built must still be 1.10
            src = tmp_path / f"demo_v{v}.md"
            src.write_text(
                _doc("## Tab\n\nbody v" + v + "\n").replace('version: "1.0"', f'version: "{v}"'),
                encoding="utf-8",
            )
            paths.append(str(src))
        args = argparse.Namespace(paths=paths, output=None, theme=None, no_versioning=False)
        assert cmd_build(args) == 0
        assert "body v1.10" in (tmp_path / "demo.html").read_text(encoding="utf-8")


class TestTabContainerIdsReserved:
    def test_label_cannot_reuse_tab_container_id(self) -> None:
        html = build_md_html(_doc('## Alpha <span id="tab-beta">x</span>\n\na\n\n## Beta\n\nb\n'))
        assert html.count('id="tab-beta"') == 1

    def test_banner_cannot_reuse_tab_container_id(self) -> None:
        doc = _doc("## Alpha\n\na\n\n## Beta\n\nb\n")
        fm_end = doc.index("\n---", 4)
        banner = (
            "\nbanners:\n  - kind: info\n    title: T\n    body: '<span id=\"tab-beta\">x</span>'"
        )
        html = build_md_html(doc[:fm_end] + banner + doc[fm_end:])
        assert html.count('id="tab-beta"') == 1
