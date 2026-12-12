"""Atheris coverage-guided fuzz harness (also detected by OpenSSF Scorecard).

Run: uv run --with atheris python fuzz/fuzz_build.py -atheris_runs=100000
The hypothesis tests in tests/ cover the same contract on every CI run.
"""

import sys

import atheris  # type: ignore[import-untyped, import-not-found, unused-ignore]

with atheris.instrument_imports():
    from research_buddy.build_md import build_md_html
    from research_buddy.clean_md import clean_md_text
    from research_buddy.md_common import parse_frontmatter


def test_one_input(data: bytes) -> None:
    text = atheris.FuzzedDataProvider(data).ConsumeUnicodeNoSurrogates(4000)
    build_md_html(text)
    fm, _ = parse_frontmatter(text)
    clean_md_text(text, fm or {})


if __name__ == "__main__":
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()
