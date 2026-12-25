"""Mechanical validation for Research Buddy v2 Markdown research documents.

Implements the Self-validation spec from the v2 starter. Returns a list of
Issue objects; empty list = pass.

Checks performed on a single file:
  1. YAML frontmatter parses; required fields present (and non-null in
     project mode).
  2. Anchor pairing: every <!-- @anchor: X --> has matching <!-- @end: X -->.
  3. Entry-block link targets: every <!-- @rule: R-XXX-N --> has a matching
     <a id="r-xxx-n"></a>; same for @da and @session.
  4. Cross-link resolution: every [text](#anchor) resolves to a real heading
     slug or <a id> tag.
  5. Filename / version / changelog consistency.
  6. ID uniqueness in the queue and tracker tables.

Diff-based checks (require --prior):
  7. Anchor preservation: no anchors removed since prior version.
  8. Append-only invariant: Discarded Alternatives, References, and Changelog
     never lose entries.

Plain-text-reference scanning is intentionally not in this version — it is
hard to do without false positives on illustrative examples in the framework
prose. The agent handles it semantically.

Usage:
    python -m research_buddy.validator_md FILE [--prior PRIOR] [--json]

Exit codes:
    0 — all mechanical checks passed (warnings allowed)
    1 — one or more errors
    2 — file not found / unreadable
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from research_buddy.build_md import document_references
from research_buddy.clean_md import collect_framework_targets
from research_buddy.entry_diff import (
    first_edited_cell,
    first_edited_line,
    headed_entries,
    marked_entries,
    table_rows,
)
from research_buddy.fileio import project_root_for, read_text_or_error
from research_buddy.images import ImageError, is_image_data_uri, resolve_image
from research_buddy.md_common import FENCE_RE, line_in_fence, parse_frontmatter

# ---------------------------------------------------------------------------
# Issue type and helpers
# ---------------------------------------------------------------------------

REQUIRED_FRONTMATTER_FIELDS: list[str | tuple[str, ...]] = [
    "doc_format_version",
    "research_buddy_version",
    "version",
    "date",
    "file_name",
    "title",
    ("language", "code"),
    ("project", "domain"),
]

_VALID_AGENT_STATES: frozenset[str] = frozenset({"needs_session_zero", "ready", "complete"})


@dataclass
class Issue:
    severity: str  # "error" | "warning" | "info"
    code: str
    message: str
    line: int = 0  # 1-indexed; 0 = no line context

    def format(self, filename: str = "") -> str:
        loc = (
            f"{filename}:{self.line}"
            if self.line and filename
            else (f"line {self.line}" if self.line else "")
        )
        prefix = f"[{self.severity.upper()}] {self.code}"
        if loc:
            return f"  {loc:>20}  {prefix}: {self.message}"
        return f"  {'':>20}  {prefix}: {self.message}"


# ---------------------------------------------------------------------------
# Fence-aware line scanning
# ---------------------------------------------------------------------------


def _check_unclosed_fence(lines: list[str]) -> list[Issue]:
    """Error if a fenced code block is opened but never closed before EOF.

    An unclosed fence swallows the rest of the document — every later marker,
    link, and heading is treated as code — so the other structural checks go
    quiet. Flagging it explicitly turns that silent corruption into one clear
    error pointing at the opener.
    """
    current: str | None = None
    opening_line = 0
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if current is None:
            m = FENCE_RE.match(stripped)
            if m:
                current = m.group(1)
                opening_line = i + 1
        else:
            # A closer is a line of the same fence char, at least as long as the
            # opener, with only trailing whitespace — matching `line_in_fence`'s
            # semantics without recompiling a regex each iteration.
            body = stripped.rstrip()
            if body and len(body) >= len(current) and body == current[0] * len(body):
                current = None
    if current is not None:
        return [
            Issue(
                "error",
                "unclosed-fence",
                f"fenced code block opened with {current!r} is never closed",
                opening_line,
            )
        ]
    return []


# ---------------------------------------------------------------------------
# Frontmatter
# ---------------------------------------------------------------------------


def _get_nested(d: dict[str, Any], path: str | tuple[str, ...]) -> Any:
    if isinstance(path, str):
        path = (path,)
    cur: Any = d
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return _MISSING
        cur = cur[key]
    return cur


_MISSING = object()


def _is_starter(fm: dict[str, Any]) -> bool:
    """A file is in 'starter mode' if project.domain is null."""
    return _get_nested(fm, ("project", "domain")) is None


def _path_to_str(p: str | tuple[str, ...]) -> str:
    return p if isinstance(p, str) else ".".join(p)


def _check_frontmatter(text: str, path: Path) -> list[Issue]:
    issues: list[Issue] = []
    fm, end_line = parse_frontmatter(text)
    if fm is None:
        issues.append(
            Issue(
                "error",
                "frontmatter-parse",
                "YAML frontmatter at top of file is missing or unparseable",
                1,
            )
        )
        return issues

    fmt_ver = fm.get("doc_format_version")
    legacy_ver = fm.get("format_version")
    if fmt_ver is None and legacy_ver is not None:
        issues.append(
            Issue(
                "warning",
                "deprecated-format-version-key",
                "frontmatter uses the deprecated key 'format_version'; "
                "rename to 'doc_format_version' (same value).",
                end_line,
            )
        )
        fmt_ver = legacy_ver
        fm["doc_format_version"] = legacy_ver  # satisfy required-fields check
    if fmt_ver != 2:
        issues.append(
            Issue(
                "error",
                "wrong-format-version",
                f"doc_format_version is {fmt_ver!r}, expected 2 "
                "(this validator handles v2 Markdown only)",
                end_line,
            )
        )
        # Don't continue with v2-specific checks if it's not v2
        return issues

    starter_mode = _is_starter(fm)
    for field_path in REQUIRED_FRONTMATTER_FIELDS:
        val = _get_nested(fm, field_path)
        path_str = _path_to_str(field_path)
        if val is _MISSING:
            issues.append(
                Issue(
                    "error",
                    "frontmatter-missing-field",
                    f"required frontmatter field '{path_str}' is missing",
                    end_line,
                )
            )
            continue
        if val is None and not starter_mode:
            issues.append(
                Issue(
                    "error",
                    "frontmatter-null-in-project",
                    f"frontmatter field '{path_str}' is null but project.domain is set "
                    f"(file is no longer a starter — fill this field)",
                    end_line,
                )
            )

    agent_state = fm.get("agent_state")
    if agent_state is not None and agent_state not in _VALID_AGENT_STATES:
        issues.append(
            Issue(
                "warning",
                "unknown-agent-state",
                f"agent_state value {agent_state!r} is not recognized; "
                f"expected one of: {', '.join(sorted(_VALID_AGENT_STATES))}",
                end_line,
            )
        )
    return issues


# ---------------------------------------------------------------------------
# Anchor pairing
# ---------------------------------------------------------------------------

_ANCHOR_RE = re.compile(r"^\s*<!-- @anchor:\s*(\S+)\s*-->\s*$")
_END_RE = re.compile(r"^\s*<!-- @end:\s*(\S+)\s*-->\s*$")


def _check_anchor_pairing(lines: list[str]) -> list[Issue]:
    in_fence = line_in_fence(lines)
    anchors: dict[str, int] = {}
    ends: dict[str, int] = {}
    issues: list[Issue] = []
    for i, line in enumerate(lines):
        if in_fence[i]:
            continue
        m = _ANCHOR_RE.match(line)
        if m:
            name = m.group(1)
            if name in anchors:
                # Anchors are str_replace insertion points — a duplicate makes
                # the target ambiguous, so the agent's surgery (and `locate`)
                # can land on the wrong occurrence. Must be unique.
                issues.append(
                    Issue(
                        "error",
                        "duplicate-anchor",
                        f"@anchor: {name} declared more than once (first at line {anchors[name]})",
                        i + 1,
                    )
                )
            else:
                anchors[name] = i + 1
            continue
        m = _END_RE.match(line)
        if m:
            name = m.group(1)
            if name in ends:
                issues.append(
                    Issue(
                        "error",
                        "duplicate-end",
                        f"@end: {name} declared more than once (first at line {ends[name]})",
                        i + 1,
                    )
                )
            else:
                ends[name] = i + 1

    for name, ln in sorted(anchors.items()):
        if name not in ends:
            issues.append(
                Issue("error", "anchor-no-end", f"@anchor: {name} has no matching @end", ln)
            )
    for name, ln in sorted(ends.items()):
        if name not in anchors:
            issues.append(
                Issue("error", "end-no-anchor", f"@end: {name} has no matching @anchor", ln)
            )
    return issues


# ---------------------------------------------------------------------------
# Entry-block link targets (rule / da / session)
# ---------------------------------------------------------------------------

_ENTRY_RE = re.compile(r"^\s*<!-- @(rule|da|session):\s*(\S+)\s*-->\s*$")
_A_ID_RE = re.compile(r'<a\s+id="([^"]+)"\s*>\s*</a>')


def _check_entry_link_targets(lines: list[str]) -> list[Issue]:
    in_fence = line_in_fence(lines)
    issues: list[Issue] = []
    seen_entries: dict[str, int] = {}
    for i, line in enumerate(lines):
        if in_fence[i]:
            continue
        m = _ENTRY_RE.match(line)
        if not m:
            continue
        kind, eid = m.group(1), m.group(2)
        expected = eid.lower()
        if expected in seen_entries:
            # Two markers for the same ID mean two `<a id>` targets (invalid
            # duplicate HTML id) and an ambiguous str_replace insertion point.
            # Skip the link-target lookahead — the duplicate is already flagged,
            # and re-checking it only emits noise.
            issues.append(
                Issue(
                    "error",
                    "duplicate-entry",
                    f"@{kind}: {eid} declared more than once "
                    f"(first at line {seen_entries[expected]})",
                    i + 1,
                )
            )
            continue
        seen_entries[expected] = i + 1
        # Look ahead up to 3 non-empty lines for matching <a id>
        seen_id: str | None = None
        seen_line: int = 0
        for j in range(i + 1, min(i + 4, len(lines))):
            if in_fence[j]:
                continue
            am = _A_ID_RE.search(lines[j])
            if am:
                seen_id = am.group(1)
                seen_line = j + 1
                break
        if seen_id is None:
            issues.append(
                Issue(
                    "error",
                    "entry-no-link-target",
                    f'@{kind}: {eid} has no <a id="{expected}"></a> within 3 lines',
                    i + 1,
                )
            )
        elif seen_id != expected:
            issues.append(
                Issue(
                    "error",
                    "entry-id-mismatch",
                    f'@{kind}: {eid} expects <a id="{expected}"> but found <a id="{seen_id}">',
                    seen_line,
                )
            )
    return issues


# ---------------------------------------------------------------------------
# Cross-link resolution
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(#([^)]+)\)")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")

# Executable-HTML patterns flagged in the body (warnings — see _check_dangerous_html).
_SCRIPT_RE = re.compile(r"<\s*script\b", re.IGNORECASE)
# A slash also separates a tag name from attributes (`<img/onerror=…>`), so the
# on*= handler can follow whitespace OR a slash.
_EVENT_HANDLER_RE = re.compile(r"<[^>]*?[\s/]on\w+\s*=", re.IGNORECASE)
# `javascript:` in an href/src/action attribute OR a Markdown link/image target
# `](javascript:…)` (markdown-it can render the latter to an executable <a>).
_JS_URI_RE = re.compile(
    r"(?:href|src|action)\s*=\s*[\"']?\s*javascript:|\(\s*javascript:", re.IGNORECASE
)


def _check_cross_links(text: str, lines: list[str], link_targets: set[str]) -> list[Issue]:
    in_fence = line_in_fence(lines)
    # What the HTML can resolve, plus framework targets (the build and the clean view
    # unwrap links to those into plain text).
    targets = link_targets | collect_framework_targets(text)
    issues: list[Issue] = []

    fm, _ = parse_frontmatter(text)
    starter_mode = bool(fm and _is_starter(fm))

    # Targets used illustratively in framework prose (e.g. #r-chunk-4 in examples).
    # In starter mode these are expected to be unresolved; downgrade to info.
    illustrative_patterns = re.compile(r"^(r-chunk-\d+|r-xxx-\w+|da-q\d+-\d+|da-xxx|q-\d{3})$")

    for i, line in enumerate(lines):
        if in_fence[i]:
            continue
        # Strip inline code spans so backtick-wrapped link syntax is ignored
        clean = _INLINE_CODE_RE.sub("", line)
        for m in _LINK_RE.finditer(clean):
            label, target = m.group(1), m.group(2)
            if target in targets:
                continue
            # A link to a non-existent target is a real defect (a dangling
            # reference in the rendered doc), so it's an error — except in the
            # starter, where the framework's illustrative examples are expected
            # to be unresolved.
            severity = "error"
            if starter_mode and illustrative_patterns.match(target):
                severity = "info"
            issues.append(
                Issue(
                    severity,
                    "broken-cross-link",
                    f"[{label}](#{target}) does not resolve to any heading slug or <a id>",
                    i + 1,
                )
            )
    return issues


def _check_images(sources: list[str], path: Path, lines: list[str]) -> list[Issue]:
    """Warn about every image the built page won't be able to show."""
    issues: list[Issue] = []
    for src in dict.fromkeys(sources):
        if is_image_data_uri(src):
            continue
        try:
            resolve_image(src, path.resolve().parent, project_root_for(path.resolve()))
        except ImageError as e:
            shown = src if len(src) <= 80 else src[:77] + "…"
            spellings = (src, unquote(src))
            line = next((i + 1 for i, ln in enumerate(lines) if any(s in ln for s in spellings)), 0)
            issues.append(
                Issue(
                    "warning",
                    "image-not-displayed",
                    f"image {shown!r} will not display in the HTML: {e}",
                    line,
                )
            )
    return issues


# ---------------------------------------------------------------------------
# Filename / version / changelog consistency
# ---------------------------------------------------------------------------


def _is_plain_file_name(value: object) -> bool:
    """True if `value` is safe to use as (part of) a single file name."""
    if not isinstance(value, (str, int, float)):
        return False
    name = str(value)
    return name not in {".", ".."} and not re.search(r"[/\\:\x00-\x1f\x7f]", name)


def _check_filename_version(path: Path, text: str) -> list[Issue]:
    issues: list[Issue] = []
    fm, _ = parse_frontmatter(text)
    if fm is None:
        return issues
    # `file_name` and `version` become output file names, starter files included.
    for key in ("file_name", "version"):
        value = fm.get(key)
        if value is not None and not _is_plain_file_name(value):
            issues.append(
                Issue(
                    "error",
                    "unsafe-file-name",
                    f"frontmatter {key!r} must be a plain name without path separators, "
                    f"colons or control characters (got {value!r})",
                    0,
                )
            )
    if issues or _is_starter(fm):
        # Starter file: skip filename and changelog version checks
        return issues

    version = fm.get("version")
    file_name = fm.get("file_name")

    if version is not None and not isinstance(version, str):
        # An unquoted `version: 1.10` parses as the float 1.1; the real value is lost.
        return [
            Issue(
                "error",
                "version-not-string",
                f"frontmatter 'version' must be a quoted string (got {version!r}); "
                'write version: "1.10" with quotes so MINOR 10 is not read as 1.1',
                0,
            )
        ]

    # Detect whether this is a source file (has framework block) or a clean view
    has_framework = "<!-- @anchor: framework.core -->" in text

    # Filename check
    if version and file_name:
        if has_framework:
            expected = f"{file_name}_v{version}-source.md"
        else:
            expected = f"{file_name}_v{version}.md"
        if path.name != expected:
            issues.append(
                Issue(
                    "error",
                    "filename-mismatch",
                    f"filename {path.name!r} does not match expected {expected!r}",
                    0,
                )
            )

    # Changelog top-entry version check
    cl_anchor = re.search(r"^<!-- @anchor: changelog -->\s*$", text, re.MULTILINE)
    if cl_anchor:
        rest = text[cl_anchor.end() :]
        h3_m = re.search(r"^### (.+?)\s*$", rest, re.MULTILINE)
        if h3_m and version:
            heading = h3_m.group(1)
            if f"v{version}" not in heading:
                issues.append(
                    Issue(
                        "error",
                        "changelog-version-mismatch",
                        f"first changelog entry '{heading}' does not contain v{version}",
                        0,
                    )
                )
    return issues


# ---------------------------------------------------------------------------
# ID uniqueness in queue / tracker tables
# ---------------------------------------------------------------------------


def _extract_section(text: str, anchor_id: str) -> str | None:
    """Return the text between <!-- @anchor: anchor_id --> and <!-- @end: anchor_id -->."""
    escaped = re.escape(anchor_id)
    pattern = re.compile(
        rf"^[ \t]*<!-- @anchor:[ \t]*{escaped}[ \t]*-->(?=[ \t]*$)(.*?)"
        rf"^[ \t]*<!-- @end:[ \t]*{escaped}[ \t]*-->(?=[ \t]*$)",
        re.DOTALL | re.MULTILINE,
    )
    m = pattern.search(text)
    return m.group(1) if m else None


def _extract_table_first_column(section: str) -> list[str]:
    """Extract first-column values from any markdown tables in the section."""
    out: list[str] = []
    in_table = False
    for line in section.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            in_table = False
            continue
        # Detect header separator row (|---|---|...)
        if re.match(r"^\|\s*[-:]+", s):
            in_table = True
            continue
        if in_table:
            cells = [c.strip() for c in s.strip("|").split("|")]
            if cells:
                out.append(cells[0])
    return out


def _check_id_uniqueness(text: str, lines: list[str]) -> list[Issue]:
    issues: list[Issue] = []

    queue_text = _extract_section(text, "queue")
    tracker_text = _extract_section(text, "tracker")

    queue_ids: list[str] = []
    if queue_text:
        for cell in _extract_table_first_column(queue_text):
            if re.match(r"^Q-\d+$", cell):
                queue_ids.append(cell)

    tracker_ids: list[str] = []
    if tracker_text:
        for cell in _extract_table_first_column(tracker_text):
            if re.match(r"^[QT]-\w+$", cell):
                tracker_ids.append(cell)

    # Duplicates within queue
    seen: set[str] = set()
    for qid in queue_ids:
        if qid in seen:
            issues.append(
                Issue("error", "duplicate-queue-id", f"queue ID {qid} appears more than once")
            )
        seen.add(qid)

    # Duplicates within tracker
    seen = set()
    for tid in tracker_ids:
        if tid in seen:
            issues.append(
                Issue("error", "duplicate-tracker-id", f"tracker ID {tid} appears more than once")
            )
        seen.add(tid)

    # Q-NNN appearing in both queue and tracker
    queue_q_set = set(qid for qid in queue_ids if qid.startswith("Q-"))
    tracker_q_set = set(tid for tid in tracker_ids if tid.startswith("Q-"))
    overlap = queue_q_set & tracker_q_set
    for qid in sorted(overlap):
        issues.append(
            Issue(
                "error",
                "id-in-queue-and-tracker",
                f"{qid} appears in both the queue and the tracker — "
                "done items must leave the queue",
            )
        )

    return issues


# ---------------------------------------------------------------------------
# Diff-based checks (require --prior)
# ---------------------------------------------------------------------------

# Anchors that are intentionally exempt from the anchor-removed check.
# These belong to "living sections" that are rewritten wholesale rather than
# extended incrementally. Removing such an anchor (or the whole section) from
# one version to the next is NOT a structural error.
_LIVING_ANCHORS: frozenset[str] = frozenset({"synthesis"})


def _collect_anchors(text: str) -> set[str]:
    """Collect every @anchor / @rule / @da / @session ID present in the text
    (outside fenced code blocks)."""
    lines = text.splitlines()
    in_fence = line_in_fence(lines)
    out: set[str] = set()
    patterns = [
        re.compile(r"^\s*<!-- @anchor:\s*(\S+)\s*-->\s*$"),
        re.compile(r"^\s*<!-- @rule:\s*(\S+)\s*-->\s*$"),
        re.compile(r"^\s*<!-- @da:\s*(\S+)\s*-->\s*$"),
        re.compile(r"^\s*<!-- @session:\s*(\S+)\s*-->\s*$"),
    ]
    for i, line in enumerate(lines):
        if in_fence[i]:
            continue
        for pat in patterns:
            m = pat.match(line)
            if m:
                out.add(m.group(1))
    return out


def _check_anchor_preservation(prior_text: str, new_text: str, new_lines: list[str]) -> list[Issue]:
    prior = _collect_anchors(prior_text)
    new = _collect_anchors(new_text)
    removed = prior - new
    issues: list[Issue] = []
    for name in sorted(removed):
        if name in _LIVING_ANCHORS:
            # Living sections (e.g. Deliverable Synthesis) are rewritten
            # wholesale — their anchor disappearing across versions is expected,
            # not a structural error.
            continue
        issues.append(
            Issue(
                "error",
                "anchor-removed",
                f"anchor {name!r} present in prior version is missing from new version "
                f"(anchors must never be renamed or deleted)",
            )
        )
    return issues


def _collect_entry_ids(text: str, kind: str) -> set[str]:
    """Collect all entry IDs of a given kind (rule | da | session).

    Markers inside fenced code blocks (the framework's template examples) are
    skipped, so a `<!-- @da: DA-EXAMPLE -->` in a fence isn't mistaken for a
    live entry the append-only check must preserve.
    """
    lines = text.splitlines()
    in_fence = line_in_fence(lines)
    pattern = re.compile(rf"^\s*<!-- @{kind}:\s*(\S+)\s*-->\s*$")
    out: set[str] = set()
    for i, line in enumerate(lines):
        if in_fence[i]:
            continue
        m = pattern.match(line)
        if m:
            out.add(m.group(1))
    return out


def _reference_bullets(section: str) -> set[str]:
    """Unordered list items (`-`/`*`/`+`/`•` + space) in a section, outside
    fenced blocks.

    Used to compare References at the individual-source level: the H3 check
    only catches whole per-version subsections, not a single citation dropped
    from within one. A `---` thematic break (`-` not followed by a space) is
    not a bullet, so it's excluded.

    Ordered list items (`1.` …) are intentionally NOT matched: their marker
    renumbers when a sibling is added or removed, so exact-text membership
    would report a spurious removal. References are bullet lists by convention.
    """
    lines = section.splitlines()
    in_fence = line_in_fence(lines)
    out: set[str] = set()
    for i, line in enumerate(lines):
        if in_fence[i]:
            continue
        s = line.strip()
        if s[:1] in {"-", "*", "+", "•"} and s[1:2] == " ":
            out.add(s)
    return out


def _check_append_only(prior_text: str, new_text: str) -> list[Issue]:
    issues: list[Issue] = []
    # Discarded Alternatives: @da entries
    prior_das = _collect_entry_ids(prior_text, "da")
    new_das = _collect_entry_ids(new_text, "da")
    for name in sorted(prior_das - new_das):
        issues.append(
            Issue(
                "error",
                "da-removed",
                f"DA {name!r} from prior version is missing — "
                "Discarded Alternatives are append-only",
            )
        )

    # Reasoning Journey, References, Changelog don't use @ ID anchors per entry; we approximate
    # by counting H3 headings under each section.
    for section_id, section_label in (
        ("references", "References"),
        ("changelog", "Changelog"),
    ):
        prior_section = _extract_section(prior_text, section_id) or ""
        new_section = _extract_section(new_text, section_id) or ""
        prior_h3s = re.findall(r"^### (.+?)$", prior_section, re.MULTILINE)
        new_h3s = re.findall(r"^### (.+?)$", new_section, re.MULTILINE)
        # Every prior H3 should still be present (verbatim) in new.
        new_h3_set = set(new_h3s)
        for heading in prior_h3s:
            if heading not in new_h3_set:
                issues.append(
                    Issue(
                        "error",
                        f"{section_id}-entry-removed",
                        f"{section_label} entry '{heading}' from prior version is missing "
                        "— append-only",
                    )
                )

    # Research Tracker rows: every Q-/T- row id in prior must remain (the seed
    # T-000 placeholder is exempt — it's removed once real rows land). Tracker
    # rows have no @ marker, so anchor-preservation doesn't cover them.
    prior_tracker = _extract_section(prior_text, "tracker") or ""
    new_tracker = _extract_section(new_text, "tracker") or ""
    prior_rows = {
        c
        for c in _extract_table_first_column(prior_tracker)
        if re.match(r"^[QT]-\w+$", c) and c != "T-000"
    }
    new_rows = {c for c in _extract_table_first_column(new_tracker) if re.match(r"^[QT]-\w+$", c)}
    for row_id in sorted(prior_rows - new_rows):
        issues.append(
            Issue(
                "error",
                "tracker-row-removed",
                f"tracker row {row_id} from prior version is missing — "
                "the Research Tracker is append-only",
            )
        )

    # References at the individual-source level (the H3 check above only catches
    # whole per-version subsections).
    prior_refs = _extract_section(prior_text, "references") or ""
    new_refs = _extract_section(new_text, "references") or ""
    new_bullets = _reference_bullets(new_refs)
    for bullet in sorted(_reference_bullets(prior_refs) - new_bullets):
        shown = bullet if len(bullet) <= 60 else bullet[:57] + "…"
        issues.append(
            Issue(
                "error",
                "references-bullet-removed",
                f"reference '{shown}' from prior version is missing — References are append-only",
            )
        )

    issues.extend(_check_edited_entries(prior_text, new_text))
    return issues


def _check_edited_entries(prior_text: str, new_text: str) -> list[Issue]:
    """Report append-only entries that still exist but no longer say what they said.

    Removed entries are reported elsewhere; reference bullets are already compared
    by text in `_check_append_only`.
    """
    issues: list[Issue] = []

    def report(code: str, name: str, was: str) -> None:
        shown = was if len(was) <= 80 else was[:77] + "…"
        issues.append(
            Issue(
                "error",
                code,
                f"{name} was edited since the prior version (it said: '{shown}'). Entries are "
                "append-only: restore the text and add what changed as a new line or entry",
            )
        )

    for kind, label in (("da", "DA"), ("session", "session note")):
        new_entries = marked_entries(new_text, kind)
        for entry_id, prior_lines in marked_entries(prior_text, kind).items():
            if entry_id in new_entries:
                was = first_edited_line(prior_lines, new_entries[entry_id])
                if was is not None:
                    report(f"{kind}-edited", f"{label} {entry_id}", was)

    new_changelog = headed_entries(_extract_section(new_text, "changelog") or "")
    prior_changelog = headed_entries(_extract_section(prior_text, "changelog") or "")
    for heading, prior_blocks in prior_changelog.items():
        for block in prior_blocks:
            edits = [first_edited_line(block, new) for new in new_changelog.get(heading, [])]
            if edits and None not in edits:
                report("changelog-entry-edited", f"changelog entry '{heading}'", str(edits[-1]))

    new_rows = table_rows(_extract_section(new_text, "tracker") or "")
    for row_id, cells in table_rows(_extract_section(prior_text, "tracker") or "").items():
        if row_id in new_rows and row_id != "T-000":
            was = first_edited_cell(cells, new_rows[row_id])
            if was is not None:
                report("tracker-row-edited", f"tracker row {row_id}", was)

    return issues


# ---------------------------------------------------------------------------
# Brief-context-slot vs. live-section preflight check
# ---------------------------------------------------------------------------


# Maps the brief context-slot heading (case-insensitive prefix match) to the
# anchor ID of the source section whose entries it summarizes.
_BRIEF_SLOT_TO_ANCHOR: list[tuple[str, str, str]] = [
    ("Already-rejected approaches", "discarded", "@da"),
    ("Related prior research already settled", "tracker", "tracker-rows"),
    ("Active rules that constrain new conclusions", "rules", "@rule"),
]


def _section_has_entries(text: str, anchor: str, marker: str) -> bool:
    """True if the named section contains at least one live entry."""
    section = _extract_section(text, anchor)
    if section is None:
        return False
    if marker == "tracker-rows":
        # Count tracker rows that are not the seed T-000 placeholder.
        ids = _extract_table_first_column(section)
        return any(re.match(r"^[QT]-\w+$", i) and i != "T-000" for i in ids)
    # @rule / @da entries: just count the comment markers
    return bool(re.search(rf"^\s*<!-- {re.escape(marker)}:\s*\S+\s*-->\s*$", section, re.MULTILINE))


def _check_brief_context_slots(text: str, lines: list[str]) -> list[Issue]:
    """If the document includes a Turn 1 brief, verify that any context slot
    filled with a literal "None." actually corresponds to an empty source
    section. Mismatch suggests the agent skipped preflight."""
    issues: list[Issue] = []
    m = re.search(r"<!--\s*@brief-start\s*-->(.*?)<!--\s*@brief-end\s*-->", text, re.DOTALL)
    if not m:
        return issues
    brief = m.group(1)
    brief_start_line = text[: m.start()].count("\n") + 1

    for slot_heading, anchor, marker in _BRIEF_SLOT_TO_ANCHOR:
        # Find the heading line and the value line(s) immediately after.
        # The brief template uses a single-line value; "None." on its own
        # line is the trigger.
        heading_re = re.compile(
            rf"^{re.escape(slot_heading)}.*?$\s*(.*?)(?:^\s*$|\Z)",
            re.MULTILINE | re.DOTALL,
        )
        slot_match = heading_re.search(brief)
        if not slot_match:
            continue
        value = slot_match.group(1).strip()
        # "None." or a placeholder still reading "{{...}}" both count as empty
        if value not in {"None.", "None", ""} and not value.startswith("{{"):
            continue
        if value.startswith("{{"):
            # Unfilled placeholder is a different kind of failure; skip here
            continue
        if _section_has_entries(text, anchor, marker):
            issues.append(
                Issue(
                    "warning",
                    "brief-slot-empty-but-section-non-empty",
                    f"second-opinion brief context slot '{slot_heading}' is "
                    f"empty ('{value}') but [{anchor}] contains live entries — "
                    "preflight may have been skipped (or the agent decided "
                    "none of the live entries are relevant; if so, replace "
                    "the empty value with 'None relevant.' plus a one-line "
                    "reason)",
                    brief_start_line,
                )
            )
    return issues


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------


def _check_dangerous_html(lines: list[str]) -> list[Issue]:
    """Warn on executable-HTML in the body (outside fenced/inline code).

    v2 is LLM-authored Markdown rendered to single-file HTML that a human opens
    in a browser (the renderer runs Jinja with autoescape off and passes raw
    HTML through), so a `<script>`, an inline `on*=` event handler, or a
    `javascript:` URI is a prompt-injection / trust concern. These are warnings,
    not errors — a document may legitimately discuss such an example — but the
    author should see them.
    """
    in_fence = line_in_fence(lines)
    issues: list[Issue] = []
    for i, line in enumerate(lines):
        if in_fence[i]:
            continue
        clean = _INLINE_CODE_RE.sub("", line)
        if _SCRIPT_RE.search(clean):
            issues.append(
                Issue(
                    "warning",
                    "unsafe-html-script",
                    "<script> in the document body — it executes when the HTML is opened; "
                    "remove it or move it inside a fenced code block",
                    i + 1,
                )
            )
        if _EVENT_HANDLER_RE.search(clean):
            issues.append(
                Issue(
                    "warning",
                    "unsafe-html-event-handler",
                    "inline HTML event handler (on…=) in the document body — "
                    "remove it or move it inside a fenced code block",
                    i + 1,
                )
            )
        if _JS_URI_RE.search(clean):
            issues.append(
                Issue(
                    "warning",
                    "unsafe-html-js-uri",
                    "javascript: URI in the document body — "
                    "remove it or move it inside a fenced code block",
                    i + 1,
                )
            )
    return issues


def validate_md(path: Path, prior: Path | None = None) -> list[Issue]:
    text = read_text_or_error(path)
    lines = text.splitlines()

    issues: list[Issue] = []
    issues.extend(_check_frontmatter(text, path))
    # If frontmatter is unparseable or wrong doc_format_version, bail early —
    # the other checks assume v2 structure.
    if any(
        i.code in {"frontmatter-parse", "wrong-format-version"} and i.severity == "error"
        for i in issues
    ):
        return issues

    issues.extend(_check_unclosed_fence(lines))
    issues.extend(_check_anchor_pairing(lines))
    issues.extend(_check_entry_link_targets(lines))
    link_targets, image_sources = document_references(text)
    issues.extend(_check_cross_links(text, lines, link_targets))
    issues.extend(_check_images(image_sources, path, lines))
    issues.extend(_check_filename_version(path, text))
    issues.extend(_check_id_uniqueness(text, lines))
    issues.extend(_check_brief_context_slots(text, lines))
    issues.extend(_check_dangerous_html(lines))

    if prior is not None:
        prior_text = read_text_or_error(prior)
        issues.extend(_check_anchor_preservation(prior_text, text, lines))
        issues.extend(_check_append_only(prior_text, text))

    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a Research Buddy v2 Markdown research document."
    )
    parser.add_argument("file", type=Path, help="Path to the .md file to validate")
    parser.add_argument(
        "--prior",
        type=Path,
        default=None,
        help="Optional prior version of the same file (enables anchor-preservation "
        "and append-only checks)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of a human-readable report",
    )
    args = parser.parse_args(argv)

    if not args.file.is_file():
        print(f"Error: {args.file} not found or not a file", file=sys.stderr)
        return 2
    if args.prior is not None and not args.prior.is_file():
        print(f"Error: --prior {args.prior} not found or not a file", file=sys.stderr)
        return 2

    issues = validate_md(args.file, args.prior)
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    infos = [i for i in issues if i.severity == "info"]

    if args.json:
        out = {
            "file": str(args.file),
            "prior": str(args.prior) if args.prior else None,
            "passed": len(errors) == 0,
            "counts": {
                "error": len(errors),
                "warning": len(warnings),
                "info": len(infos),
            },
            "issues": [
                {"severity": i.severity, "code": i.code, "message": i.message, "line": i.line}
                for i in issues
            ],
        }
        print(json.dumps(out, indent=2))
    else:
        if not issues:
            print(f"\u2714  {args.file.name}: all mechanical checks passed.")
        else:
            print(
                f"\n  {args.file.name}: {len(errors)} error(s), "
                f"{len(warnings)} warning(s), {len(infos)} info\n"
            )
            for issue in issues:
                print(issue.format(args.file.name))
            print()
            if errors:
                print(f"\u2718  {len(errors)} error(s).")
            else:
                print("\u2714  no errors (warnings/info only).")

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
