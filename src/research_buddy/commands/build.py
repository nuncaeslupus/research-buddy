"""`build` command — render HTML from a v2 Markdown source file."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from research_buddy.build_md import build_md_html
from research_buddy.clean_md import parse_frontmatter as parse_md_frontmatter
from research_buddy.fileio import (
    FileReadError,
    atomic_write,
    project_root_for,
    read_text_or_error,
)
from research_buddy.images import LARGE_IMAGE_BYTES, ImageEmbedder
from research_buddy.validator_md import validate_md

_VER_SUFFIX = r"_v\d+(?:[._]\d+)*(?:-source)?$"


def _frontmatter_theme_path(value: object, md_path: Path, project_root: Path) -> Path:
    """Resolve the frontmatter `theme_css` field to a `.css` file inside the project.

    The document is agent-authored and the file's contents end up in the page, so
    (unlike the user's own `--theme`) the field can't name anything else. Tried
    relative to the document first, then to the project root. Raises ValueError.
    """
    root = project_root.resolve()
    path = (md_path.parent / str(value)).resolve()
    if not path.exists():
        path = (root / str(value)).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != ".css":
        raise ValueError(
            f"frontmatter theme_css {str(value)!r} must be a .css file inside the project "
            "folder (use --theme to pick a file from elsewhere)"
        )
    return path


def _output_path(folder: Path, name: str) -> Path:
    """`folder/name`, refusing a `name` that would land anywhere but directly in `folder`."""
    path = folder / name
    if path.name != name or path.parent.resolve() != folder.resolve():
        raise ValueError(f"output name {name!r} is not a plain file name")
    return path


def perform_build_md(
    md_path: Path,
    project_root: Path,
    theme: str | None = None,
    output: str | None = None,
    no_versioning: bool = False,
) -> int:
    """Build HTML from a v2 Markdown source file."""
    print(f"Reading {md_path.name}…")
    try:
        text = read_text_or_error(md_path)
    except FileReadError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    md_issues = validate_md(md_path)
    errors = [i for i in md_issues if i.severity == "error"]
    if md_issues:
        sev_counts = (
            f"{len(errors)} error(s), "
            f"{sum(1 for i in md_issues if i.severity == 'warning')} warning(s)"
        )
        print(f"\n⚠  {sev_counts} in {md_path.name}:")
        for issue in md_issues:
            line_str = f" (line {issue.line})" if issue.line else ""
            print(f"   [{issue.severity.upper()}] {issue.code}: {issue.message}{line_str}")
        print()

    fm, _ = parse_md_frontmatter(text)
    fm = fm or {}

    # Theme cascade (highest priority first):
    # 1. Explicit `--theme PATH` CLI flag
    # 2. Frontmatter `theme_css` field (a .css file inside the project)
    # 3. Conventional `theme.css` next to the project root
    theme_css = None
    explicit_theme = bool(theme or fm.get("theme_css"))
    if theme:
        theme_path = Path(theme)
    elif fm.get("theme_css"):
        try:
            theme_path = _frontmatter_theme_path(fm["theme_css"], md_path, project_root)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
    else:
        theme_path = project_root / "theme.css"
    if explicit_theme and not theme_path.is_file():
        print(f"Error: theme file not found: {theme_path}", file=sys.stderr)
        return 1
    if theme_path.is_file():
        try:
            theme_css = read_text_or_error(theme_path)
        except FileReadError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        print(f"Using theme: {theme_path.name}")

    # Don't render a document the validator rejects — a broken anchor, dangling
    # cross-link, or unclosed fence produces corrupt HTML. Warnings don't block.
    if errors:
        print(
            f"Aborting: {len(errors)} validation error(s) — fix them (or build the "
            "prior version) before rendering.",
            file=sys.stderr,
        )
        return 1

    base_name = fm.get("file_name") or re.sub(_VER_SUFFIX, "", md_path.stem)
    # An unfilled starter has `version: null`: there is no version to archive yet.
    version = fm.get("version")
    versioned_path: Path | None = None
    try:
        if version and not no_versioning:
            versioned_path = _output_path(project_root / "versions", f"{base_name}_v{version}.html")
        stable_path = (
            Path(output).resolve() if output else _output_path(project_root, f"{base_name}.html")
        )
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    print("Building HTML…")
    embed_image = ImageEmbedder(md_path.parent, project_root)
    html = build_md_html(text, theme_css=theme_css, embed_image=embed_image)
    for image, size in embed_image.sizes.items():
        if size > LARGE_IMAGE_BYTES:
            print(
                f"⚠  {image.name} adds {size / 1_000_000:.1f} MB to the page; consider shrinking it"
            )

    if versioned_path:
        versioned_path.parent.mkdir(exist_ok=True)
        atomic_write(versioned_path, html)
        print(f"Written → versions/{versioned_path.name}")
    stable_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(stable_path, html)

    size_kb = len(html.encode()) / 1024
    print(f"Written → {stable_path} ({size_kb:.0f} KB)")
    return 0


def _version_key(version: object) -> tuple[int, ...]:
    """Numeric sort key for a version string (`1.10` > `1.9`); unparsable -> ()."""
    parts = re.findall(r"\d+", str(version))
    return tuple(int(p) for p in parts)


def _order_paths(paths: list[Path]) -> list[Path]:
    """Order sources so, per file_name, the highest version is built last.

    Each build rewrites the stable `<file_name>.html`, so building ascending by
    numeric version leaves it pointing at the newest source regardless of the
    order the paths were given in. Unreadable files keep their relative order.
    """

    def key(path: Path) -> tuple[str, tuple[int, ...]]:
        try:
            fm, _ = parse_md_frontmatter(read_text_or_error(path))
        except FileReadError:
            fm = None
        fm = fm or {}
        base = str(fm.get("file_name") or re.sub(_VER_SUFFIX, "", path.stem))
        m = re.search(r"_v(\d+(?:[._]\d+)*)(?:-source)?$", path.stem)
        ver = fm.get("version") or (m.group(1) if m else "")
        return (base, _version_key(ver))

    return sorted(paths, key=key)  # stable: ties keep given order


def cmd_build(args: argparse.Namespace) -> int:
    """Build HTML from v2 Markdown source file(s)."""
    if args.output and len(args.paths) > 1:
        print(
            "Error: --output cannot be combined with multiple input files "
            "(each build would overwrite the same output). Build them one at a time.",
            file=sys.stderr,
        )
        return 1
    exit_code = 0
    resolved = [Path(p).resolve() for p in args.paths]
    ordered = _order_paths([p for p in resolved if p.suffix == ".md" and p.is_file()])
    queue = [p for p in resolved if p not in ordered] + ordered  # errors first, then builds
    for md_path in queue:
        if md_path.suffix != ".md":
            print(
                f"Error: {md_path} is not a .md file. "
                "v1 JSON support was removed (use research-buddy<3 to migrate).",
                file=sys.stderr,
            )
            exit_code = 1
            continue
        if not md_path.is_file():
            print(f"Error: {md_path} not found.", file=sys.stderr)
            exit_code = 1
            continue
        project_root = project_root_for(md_path)
        rc = perform_build_md(md_path, project_root, args.theme, args.output, args.no_versioning)
        if rc != 0:
            exit_code = rc
    return exit_code
