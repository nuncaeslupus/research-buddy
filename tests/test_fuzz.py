"""Property/fuzz tests: untrusted v2 Markdown must never crash the renderer or validator.

Agent- or user-authored documents are the tool's untrusted input. Arbitrary text
must either render/validate cleanly or raise one of the documented errors; any
other exception is a bug.
"""

from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from research_buddy.build_md import build_md_html
from research_buddy.clean_md import clean_md_text
from research_buddy.md_common import parse_frontmatter
from research_buddy.validator_md import validate_md

_FM = "---\ndoc_format_version: 2\ntitle: T\nversion: '1.0'\ndate: 2026-01-01\n---\n"
_FRAGMENTS = st.sampled_from(
    [
        "<!-- @anchor: x -->",
        "<!-- @end: x -->",
        "```",
        "<script>alert(1)</script>",
        "[a](#b)",
        "## H",
        "| a | b |\n|---|---|",
        "<svg><foreignObject/></svg>",
        "---",
        "\x00",
    ]
)
_BODY = st.lists(st.one_of(st.text(max_size=80), _FRAGMENTS), max_size=12).map("\n".join)

_SETTINGS = settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


@_SETTINGS
@given(body=_BODY)
def test_build_never_crashes_on_arbitrary_body(body: str) -> None:
    html = build_md_html(_FM + body)
    assert "<script>alert(1)</script>" not in html


@_SETTINGS
@given(text=st.text(max_size=400))
def test_build_never_crashes_on_arbitrary_text(text: str) -> None:
    build_md_html(text)


@_SETTINGS
@given(text=st.text(max_size=400))
def test_frontmatter_and_clean_total(text: str) -> None:
    fm, _ = parse_frontmatter(text)
    clean_md_text(text, fm or {})


@_SETTINGS
@given(body=_BODY)
def test_validate_never_crashes(tmp_path_factory: pytest.TempPathFactory, body: str) -> None:
    path = tmp_path_factory.mktemp("fz") / "demo_v1.0-source.md"
    path.write_text(_FM + body, encoding="utf-8")
    validate_md(path)
