"""`research_buddy.document`: the one parser of a source file's structure.

The first class holds the cases where commands used to disagree about the same file;
the last one keeps a second parser from appearing.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import research_buddy
from research_buddy.bump import pop_queue_row
from research_buddy.clean_md import strip_framework_block
from research_buddy.diff_summary import build_summary
from research_buddy.document import FRAMEWORK_END, FRAMEWORK_START, Document, line_in_fence
from research_buddy.turn1 import first_queue_row
from research_buddy.upgrade_md import _find_framework_bounds
from research_buddy.validator_md import _check_append_only, _check_id_uniqueness

_QUEUE = """<!-- @anchor: queue -->
| ID | Topic | Objective |
|----|-------|-----------|
<!-- Examples:
| Q-001 | example | example |
-->

| Q-002 | Real | Goal |
| Q-002 | Again | Goal |
<!-- @end: queue -->
"""


class TestEveryCommandAgrees:
    def test_framework_markers_shown_in_a_fence_are_not_the_framework(self) -> None:
        text = (
            f"intro\n```\n{FRAMEWORK_START}\n```\nkept\n"
            f"{FRAMEWORK_START}\nmanual\n{FRAMEWORK_END}\nafter\n"
        )
        assert strip_framework_block(text) == f"intro\n```\n{FRAMEWORK_START}\n```\nkept\nafter\n"
        assert _find_framework_bounds(text, "source") == (5, 7)

    def test_commented_example_rows_do_not_hide_the_live_ones(self) -> None:
        assert first_queue_row(_QUEUE) == ("Q-002", "Real", "Goal")
        body = Document(_QUEUE).section_text("queue") or ""
        assert pop_queue_row(body, "Q-002")[1] == "Real"
        assert [i.code for i in _check_id_uniqueness(Document(_QUEUE))] == ["duplicate-queue-id"]

    def test_a_section_shown_in_a_fence_first_is_not_the_section(self) -> None:
        example = "```\n<!-- @anchor: queue -->\nexample\n<!-- @end: queue -->\n```\n"
        assert Document(example).section_text("queue") is None
        assert first_queue_row(example + _QUEUE) == ("Q-002", "Real", "Goal")

    def test_a_fenced_rule_is_not_an_entry(self) -> None:
        def doc(version: str, body: str) -> str:
            head = f'---\nversion: "{version}"\n---\n<!-- @anchor: rules -->\n'
            return f"{head}{body}<!-- @end: rules -->\n"

        old = doc("1.0", "")
        new = doc("1.1", "```\n<!-- @rule: R-X-1 -->\n```\n")
        assert "R-X-1" not in build_summary(old, new)
        assert _check_append_only(new, old) == []


class TestDocument:
    def test_only_line_feeds_end_a_line(self) -> None:
        text = "a\u2028b\x0cc\n<!-- @anchor: x -->\n"
        doc = Document(text)
        assert doc.markers == [(1, "anchor", "x")]
        assert doc.replace(1, 1, []) == text

    def test_empty_source(self) -> None:
        doc = Document("")
        assert (doc.markers, doc.rows, doc.frontmatter_end) == ([], [], None)
        assert doc.section("x").lines == [""]

    def test_replace_keeps_the_other_lines(self) -> None:
        assert Document("a\nb\nc\nd\n").replace(1, 3, ["x"]) == "a\nx\nd\n"

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("```\nx\n```\ny", [True, True, True, False]),
            ("````\n```\n````\ny", [True, True, True, False]),
            ("~~~\n```\n~~~\ny", [True, True, True, False]),
            ("```\n``` py\n```\ny", [True, True, True, False]),
            ("<!--\n```\n-->\ny", [False] * 4),
            ("text\n\n    ```\ny", [False] * 4),
            ("1. item\n\n    ```\n    x\n    ```\ny", [False, False, True, True, True, False]),
            ("- item\n\npara\n\n\t```\ny", [False] * 6),
        ],
    )
    def test_in_fence(self, text: str, expected: list[bool]) -> None:
        assert line_in_fence(text.split("\n")) == expected

    def test_unclosed_fence(self) -> None:
        assert Document("a\n~~~~ py\nb").unclosed_fence == (1, "~~~~")
        assert Document("```\n```").unclosed_fence is None

    @pytest.mark.parametrize(
        "line", ["use `<!--` here", "use <!-- here", "    <!-- code", "<!-- a --> `<!--`"]
    )
    def test_a_comment_opener_inside_a_line_is_text(self, line: str) -> None:
        doc = Document(f"{line}\n```\n<!-- @da: D -->\n```\n<!-- @da: E -->")
        assert doc.names("da") == {"E"}
        assert doc.unclosed_fence is None

    def test_a_comment_opener_in_a_cell_does_not_hide_the_next_rows(self) -> None:
        table = "| ID | T |\n|---|---|\n| Q-1 | the <!-- token |\n| Q-2 | x |"
        assert [r.cells[0] for r in Document(table).rows] == ["Q-1", "Q-2"]

    @pytest.mark.parametrize("dashes", ["| - | n/a |", "| - | - |"])
    def test_a_row_of_dashes_is_not_a_separator(self, dashes: str) -> None:
        table = f"| ID | T |\n|---|:-:|\n| T-1 | x |\n{dashes}\n| T-2 | y |"
        assert [(r.cells[0], r.header) for r in Document(table).rows] == [
            (cell, ["ID", "T"]) for cell in ("T-1", "-", "T-2")
        ]

    def test_section_needs_its_end_after_it(self) -> None:
        assert Document("<!-- @end: a -->\n<!-- @anchor: a -->\nx").section_span("a") is None

    def test_entries_stop_at_the_next_marker(self) -> None:
        text = "<!-- @rule: A -->\n1\n<!-- @da: B -->\n2\n<!-- @rule: C -->\n3"
        assert Document(text).entries("rule") == {"A": ["1"], "C": ["3"]}

    def test_subsections_skip_fenced_headings(self) -> None:
        text = "pre\n### One\na\n```\n### No\n```\n### One\nb"
        assert Document(text).subsections() == [
            ("One", ["a", "```", "### No", "```"]),
            ("One", ["b"]),
        ]

    def test_rows_belong_to_their_own_table(self) -> None:
        text = "| A |\n|---|\n| 1 |\n\n| B | C |\n|---|---|\n| 2 | x \\| y |\ntext\n| 3 |"
        assert [(r.line, r.cells, r.header) for r in Document(text).rows] == [
            (2, ["1"], ["A"]),
            (6, ["2", "x \\| y"], ["B", "C"]),
        ]


# Text that only a parser of the source's structure would look for.
_STRUCTURE = re.compile(r"@\W*(anchor|end|rule|da|session)\b|```|~~~|`\{3|^\^?(\\s\*)?\\\|")
_LOOKUPS = {"startswith", "endswith", "find", "index", "split", "partition", "count"}
# Reads a command-line argument, not a document.
_ALLOWED = {("locate.py", r"^@(?:end|anchor):\s*")}


def _strings(node: ast.AST) -> list[str]:
    return [
        n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def _structure_lookups(source: str) -> list[str]:
    """Strings of `_STRUCTURE` that the code matches or compares text with."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Compare):
            found += _strings(node)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if node.func.attr in _LOOKUPS or (isinstance(owner, ast.Name) and owner.id == "re"):
                found += [s for arg in node.args[:1] for s in _strings(arg)]
            if node.func.attr == "startswith" and "|" in _strings(node):
                found.append(r"\|")
    return [s for s in found if _STRUCTURE.search(s)]


class TestNoOtherParser:
    def test_the_check_sees_the_parsers_this_module_replaced(self) -> None:
        for old in (
            'm = re.search(r"^<!-- @anchor: changelog -->$", text)',
            'x = "<!-- @anchor: framework.core -->" in text',
            'x = re.compile(r"^(`{3,}|~{3,})")',
            'x = line.lstrip().startswith("|")',
            'x = re.compile(rf"<!-- @{kind}:|@(rule|da):")',
        ):
            assert _structure_lookups(old), old

    def test_only_document_py_reads_the_structure(self) -> None:
        root = Path(research_buddy.__file__).parent
        offenders = [
            (path.name, text)
            for path in sorted(root.rglob("*.py"))
            if path.name != "document.py"
            for text in _structure_lookups(path.read_text(encoding="utf-8"))
            if (path.name, text) not in _ALLOWED
        ]
        assert offenders == []
