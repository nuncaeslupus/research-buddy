"""Supplementary CLI coverage — error paths, MD pipeline, main() dispatch.

Companion to test_main.py: that file covers the init happy path; this one targets
the branches the original suite skipped — argparse wiring, clean /
upgrade-md / validate-md handlers, prior-flag validation, and the theme-cascade
fallbacks.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest


def _scaffold_md(tmp_path: Path) -> Path:
    """Scaffold a fresh v2 Markdown source via `init` and return its path."""
    from argparse import Namespace

    from research_buddy.main import cmd_init

    cmd_init(Namespace(path=str(tmp_path / "p"), title=None, subtitle=None))
    return tmp_path / "p" / "source" / "research-document.md"


# ---------------------------------------------------------------------------
# main() — argparse + dispatch
# ---------------------------------------------------------------------------


class TestMainDispatch:
    """`main()` parses argv, picks a handler, and calls sys.exit(rc)."""

    def _run_main(self, argv: list[str]) -> int:
        from research_buddy.main import main

        with patch.object(sys, "argv", argv), pytest.raises(SystemExit) as exc:
            main()
        code = exc.value.code
        return int(code) if code is not None else 0

    def test_init_via_main(self, tmp_path: Path) -> None:
        target = tmp_path / "fresh"
        rc = self._run_main(["research-buddy", "init", str(target)])
        assert rc == 0
        assert (target / "source" / "research-document.md").exists()

    def test_build_via_main(self, tmp_path: Path) -> None:
        md = _scaffold_md(tmp_path)
        rc = self._run_main(["research-buddy", "build", str(md), "--no-versioning"])
        assert rc in (0, 1)

    def test_validate_via_main(self, tmp_path: Path) -> None:
        md = _scaffold_md(tmp_path)
        rc = self._run_main(["research-buddy", "validate", str(md)])
        assert rc in (0, 1)

    def test_no_subcommand_errors(self) -> None:
        # argparse exits with code 2 on missing required subcommand
        from research_buddy.main import main

        with patch.object(sys, "argv", ["research-buddy"]), pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 2


# ---------------------------------------------------------------------------
# cmd_clean — strip framework from v2 source
# ---------------------------------------------------------------------------


class TestClean:
    """`research-buddy clean <source.md>` → clean-view .md."""

    def _args(self, paths: list[str], output: str | None = None) -> object:
        from argparse import Namespace

        return Namespace(paths=paths, output=output)

    def _scaffold_filled_md(self, tmp_path: Path) -> Path:
        """Create a v2 source file with project.domain filled (so clean accepts it)."""
        src = _scaffold_md(tmp_path)
        # The fresh starter has `project.domain: null` and `version: null`,
        # which clean_md rejects. Patch the frontmatter so the file represents
        # a real post-session-zero source.
        text = src.read_text(encoding="utf-8")
        text = text.replace("version: null", 'version: "1.0"', 1)
        text = text.replace("date: null", 'date: "2026-05-17"', 1)
        text = text.replace("  domain: null", '  domain: "Test domain"', 1)
        out = tmp_path / "p" / "source" / "demo_v1.0-source.md"
        out.write_text(text, encoding="utf-8")
        return out

    def test_clean_happy_path(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_clean

        md_path = self._scaffold_filled_md(tmp_path)
        rc = cmd_clean(self._args([str(md_path)]))
        assert rc == 0

    def test_clean_rejects_non_md(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_clean

        bogus = tmp_path / "x.json"
        bogus.write_text("{}")
        rc = cmd_clean(self._args([str(bogus)]))
        assert rc == 1

    def test_clean_missing_file(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_clean

        rc = cmd_clean(self._args([str(tmp_path / "ghost.md")]))
        assert rc == 1

    def test_clean_invalid_md(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_clean

        bad = tmp_path / "bad.md"
        bad.write_text("no frontmatter, no anchors\n")
        rc = cmd_clean(self._args([str(bad)]))
        assert rc == 2


# ---------------------------------------------------------------------------
# cmd_validate — v2 Markdown path + --prior
# ---------------------------------------------------------------------------


class TestValidateMd:
    """The MD path of `cmd_validate`, including the --prior flag."""

    def _args(self, paths: list[str], prior: str | None = None) -> object:
        from argparse import Namespace

        return Namespace(paths=paths, prior=prior)

    def test_validate_md_clean(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_validate

        md = _scaffold_md(tmp_path)
        rc = cmd_validate(self._args([str(md)]))
        # Fresh starter MD may emit info-tier messages but no errors
        assert rc in (0, 1)

    def test_validate_md_missing_file(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_validate

        rc = cmd_validate(self._args([str(tmp_path / "missing.md")]))
        assert rc == 1

    def test_validate_md_with_broken_anchors_reports_errors(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_validate

        bad = tmp_path / "broken.md"
        bad.write_text(
            "---\n"
            'doc_format_version: 2\nresearch_buddy_version: "1.10.0"\n'
            'title: Bad\nversion: "1.0"\ndate: "2026-05-17"\n'
            "---\n\n"
            "<!-- @anchor: orphan -->\n"
            "Body text with no closing marker.\n"
        )
        rc = cmd_validate(self._args([str(bad)]))
        assert rc == 1

    def test_validate_prior_missing(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_validate

        md = _scaffold_md(tmp_path)
        rc = cmd_validate(self._args([str(md)], prior=str(tmp_path / "no-such-prior.md")))
        # --prior pointing to a non-existent file is a hard error: exit 2
        assert rc == 2

    def test_validate_rejects_non_md(self, tmp_path: Path) -> None:
        """A non-.md path is an error now that v1 JSON support is gone."""
        from research_buddy.main import cmd_validate

        bogus = tmp_path / "x.json"
        bogus.write_text("{}")
        rc = cmd_validate(self._args([str(bogus)]))
        assert rc == 1


# ---------------------------------------------------------------------------
# _upgrade_md_file — v2 framework refresh
# ---------------------------------------------------------------------------


class TestUpgradeMd:
    """The MD path of `cmd_upgrade`."""

    def _args(
        self,
        paths: list[str],
        apply: bool = False,
        no_validate: bool = False,
    ) -> object:
        from argparse import Namespace

        return Namespace(paths=paths, apply=apply, no_validate=no_validate)

    def test_upgrade_md_already_in_sync(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_upgrade

        md = _scaffold_md(tmp_path)
        rc = cmd_upgrade(self._args([str(md)]))
        assert rc == 0

    def test_upgrade_md_dry_run_when_drifted(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_upgrade

        md = _scaffold_md(tmp_path)
        # Knock the framework block out of sync via the legacy format-version key.
        text = md.read_text(encoding="utf-8")
        md.write_text(text.replace("doc_format_version: 2", "format_version: 2"))
        rc = cmd_upgrade(self._args([str(md)]))
        assert rc == 1  # dry-run with diffs returns 1

    def test_upgrade_md_apply_writes_file(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_upgrade

        md = _scaffold_md(tmp_path)
        text = md.read_text(encoding="utf-8")
        md.write_text(text.replace("doc_format_version: 2", "format_version: 2"))
        rc = cmd_upgrade(self._args([str(md)], apply=True))
        # After --apply the file should be back in sync
        assert rc == 0
        assert "doc_format_version: 2" in md.read_text(encoding="utf-8")

    def test_upgrade_md_missing_file(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_upgrade

        rc = cmd_upgrade(self._args([str(tmp_path / "ghost.md")]))
        assert rc == 2

    def test_upgrade_rejects_non_md(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_upgrade

        bogus = tmp_path / "x.json"
        bogus.write_text("{}")
        rc = cmd_upgrade(self._args([str(bogus)]))
        assert rc == 1


# ---------------------------------------------------------------------------
# cmd_build — argument-validation branches
# ---------------------------------------------------------------------------


class TestBuildErrors:
    """Error branches in `cmd_build` (now .md-only)."""

    def _args(self, **kwargs: object) -> object:
        from argparse import Namespace

        defaults = {
            "paths": [],
            "no_versioning": False,
            "theme": None,
            "output": None,
        }
        defaults.update(kwargs)
        return Namespace(**defaults)

    def test_rejects_json_input(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_build

        bogus = tmp_path / "doc.json"
        bogus.write_text("{}")
        rc = cmd_build(self._args(paths=[str(bogus)]))
        assert rc == 1

    def test_md_file_not_found(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_build

        rc = cmd_build(self._args(paths=[str(tmp_path / "ghost.md")]))
        assert rc == 1

    def test_directory_is_rejected(self, tmp_path: Path) -> None:
        from research_buddy.main import cmd_build

        empty = tmp_path / "empty"
        empty.mkdir()
        rc = cmd_build(self._args(paths=[str(empty)]))
        assert rc == 1

    def test_output_with_multiple_paths_is_error(self, tmp_path: Path) -> None:
        """--output + multiple inputs would overwrite the same file — reject it."""
        from research_buddy.main import cmd_build

        a = tmp_path / "a.md"
        b = tmp_path / "b.md"
        a.write_text("x")
        b.write_text("x")
        rc = cmd_build(self._args(paths=[str(a), str(b)], output=str(tmp_path / "out.html")))
        assert rc == 1


# ---------------------------------------------------------------------------
# perform_build_md — MD-specific helper that drives the .md → HTML pipeline
# ---------------------------------------------------------------------------


class TestPerformBuildMd:
    """Direct tests of `perform_build_md` to exercise the theme cascade."""

    def test_explicit_theme_flag_takes_precedence(self, tmp_path: Path) -> None:
        from research_buddy.main import perform_build_md

        md = _scaffold_md(tmp_path)
        theme = tmp_path / "custom.css"
        theme.write_text(":root { --rb-test: 1 }\n")
        rc = perform_build_md(md, md.parent.parent, theme=str(theme))
        assert rc in (0, 1)
        html = (md.parent.parent / "research-document.html").read_text(encoding="utf-8")
        assert "--rb-test: 1" in html

    def test_frontmatter_theme_css_resolves_relative_to_md(self, tmp_path: Path) -> None:
        from research_buddy.main import perform_build_md

        md = _scaffold_md(tmp_path)
        # Drop a theme file alongside the md and reference it from frontmatter
        theme = md.parent / "fm-theme.css"
        theme.write_text(":root { --rb-fm: 1 }\n")
        text = md.read_text(encoding="utf-8")
        text = text.replace(
            "research_buddy_version:",
            'theme_css: "fm-theme.css"\nresearch_buddy_version:',
            1,
        )
        md.write_text(text, encoding="utf-8")
        rc = perform_build_md(md, md.parent.parent)
        assert rc in (0, 1)
        html = (md.parent.parent / "research-document.html").read_text(encoding="utf-8")
        assert "--rb-fm: 1" in html

    def test_no_versioning_skips_versions_dir(self, tmp_path: Path) -> None:
        from research_buddy.main import perform_build_md

        md = _scaffold_md(tmp_path)
        out = tmp_path / "p" / "custom.html"
        rc = perform_build_md(md, md.parent.parent, output=str(out), no_versioning=True)
        assert rc in (0, 1)
        assert out.exists()
        # versions/ should still exist (created by init) but be empty
        versions = md.parent.parent / "versions"
        assert versions.exists()
        assert not list(versions.glob("*.html"))

    def test_invalid_utf8_source_reports_cleanly(self, tmp_path: Path, capsys) -> None:
        """A non-UTF-8 .md source returns exit 1 with a clean error, no traceback."""
        from research_buddy.main import perform_build_md

        md = _scaffold_md(tmp_path)
        md.write_bytes(b"---\nbad\xff bytes\n---\n")
        rc = perform_build_md(md, md.parent.parent)
        assert rc == 1
        err = capsys.readouterr().err
        assert "invalid UTF-8 encoding" in err

    def test_invalid_utf8_theme_reports_cleanly(self, tmp_path: Path, capsys) -> None:
        """A non-UTF-8 theme file returns exit 1 with a clean error, no traceback."""
        from research_buddy.main import perform_build_md

        md = _scaffold_md(tmp_path)
        theme = tmp_path / "bad-theme.css"
        theme.write_bytes(b":root { --x: \xff }\n")
        rc = perform_build_md(md, md.parent.parent, theme=str(theme))
        assert rc == 1
        err = capsys.readouterr().err
        assert "invalid UTF-8 encoding" in err


# ---------------------------------------------------------------------------
# set_frontmatter_scalar — YAML edge cases
# ---------------------------------------------------------------------------


class TestSetFrontmatterScalar:
    """Direct tests for the YAML edge cases in `set_frontmatter_scalar`."""

    def test_no_leading_delim_returns_unchanged(self) -> None:
        from research_buddy.md_common import set_frontmatter_scalar

        text = "no frontmatter here\n"
        assert set_frontmatter_scalar(text, "title", "x") == text

    def test_no_closing_delim_returns_unchanged(self) -> None:
        from research_buddy.md_common import set_frontmatter_scalar

        text = "---\ntitle: null\n# no closing ---\n"
        assert set_frontmatter_scalar(text, "title", "x") == text

    def test_missing_key_is_noop(self) -> None:
        from research_buddy.md_common import set_frontmatter_scalar

        text = "---\nfoo: bar\n---\n"
        # Returns the input unchanged (no `title:` line to patch)
        assert set_frontmatter_scalar(text, "title", "x") == text


class TestNonUtf8Input:
    """Every subcommand reports a non-UTF-8 file cleanly instead of a traceback."""

    @pytest.mark.parametrize(
        "argv_tail",
        [
            ["validate", "{p}"],
            ["bump", "{p}", "Q-001", "--apply"],
            ["locate", "{p}", "queue"],
            ["turn1", "{p}"],
            ["diff-summary", "{p}", "{p}"],
            ["upgrade", "{p}"],
        ],
    )
    def test_reports_error_not_traceback(
        self, tmp_path: Path, capsys, argv_tail: list[str]
    ) -> None:
        from research_buddy.main import main

        bad = tmp_path / "r.md"
        bad.write_bytes(b"\xff\xfe")
        argv = ["research-buddy", *(a.format(p=bad) for a in argv_tail)]
        with patch.object(sys, "argv", argv), pytest.raises(SystemExit) as e:
            main()
        assert e.value.code == 1
        assert "invalid UTF-8" in capsys.readouterr().err


class TestBuildProjectRoot:
    def test_build_from_init_layout_fills_top_level_versions(self, tmp_path: Path) -> None:
        from argparse import Namespace

        from research_buddy.main import cmd_build

        md = _scaffold_md(tmp_path)
        text = md.read_text(encoding="utf-8")
        text = re.sub(r"^version: null", 'version: "1.0"', text, count=1, flags=re.MULTILINE)
        md.write_text(text, encoding="utf-8")
        rc = cmd_build(Namespace(paths=[str(md)], output=None, theme=None, no_versioning=False))
        assert rc == 0
        root = md.parent.parent
        assert list((root / "versions").glob("*.html"))
        assert not (md.parent / "versions").exists()

    def test_unfilled_starter_writes_no_versioned_copy(self, tmp_path: Path) -> None:
        from research_buddy.main import perform_build_md

        md = _scaffold_md(tmp_path)
        root = md.parent.parent
        assert perform_build_md(md, root) == 0
        assert (root / "research-document.html").is_file()
        assert not list((root / "versions").iterdir())


def _set_frontmatter(md: Path, line: str) -> None:
    """Replace (or add) one top-level frontmatter line."""
    key = line.split(":", 1)[0]
    text = md.read_text(encoding="utf-8")
    text = re.sub(rf"^{key}:.*\n", "", text, count=1, flags=re.MULTILINE)
    md.write_text(text.replace("---\n", f"---\n{line}\n", 1), encoding="utf-8")


class TestBuildStaysInProject:
    @pytest.mark.parametrize(
        "line", ['file_name: "../out"', 'file_name: "a/b"', 'version: "1/../x"']
    )
    @pytest.mark.parametrize("gated", [True, False])
    def test_output_name_must_be_plain(
        self, tmp_path: Path, line: str, gated: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Refused by the validator and, independently, by the build itself."""
        from research_buddy.main import perform_build_md

        md = _scaffold_md(tmp_path)
        _set_frontmatter(md, line)
        if not gated:
            monkeypatch.setattr("research_buddy.commands.build.validate_md", lambda _p: [])
        assert perform_build_md(md, md.parent.parent) == 1
        assert not list(tmp_path.rglob("*.html"))

    @pytest.mark.parametrize("value", ["../../outside.css", "notes.txt", "{abs}"])
    def test_theme_css_must_be_project_css(
        self, tmp_path: Path, value: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from research_buddy.main import perform_build_md

        md = _scaffold_md(tmp_path)
        outside = tmp_path / "outside.css"
        outside.write_text("/* MARK */")
        (md.parent / "notes.txt").write_text("/* MARK */")
        _set_frontmatter(md, f'theme_css: "{value.format(abs=outside)}"')
        assert perform_build_md(md, md.parent.parent) == 1
        assert "inside the project" in capsys.readouterr().err
        assert not list(tmp_path.rglob("*.html"))
        # The user's own flag may point anywhere.
        assert perform_build_md(md, md.parent.parent, theme=str(outside)) == 0


class TestCleanOutput:
    def test_output_with_several_inputs_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from argparse import Namespace

        from research_buddy.main import cmd_clean

        out = tmp_path / "out.md"
        assert cmd_clean(Namespace(paths=["a.md", "b.md"], output=str(out))) == 1
        assert "--output cannot be combined" in capsys.readouterr().err
        assert not out.exists()
