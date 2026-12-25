"""Images: local ones are embedded in the page, the rest are reported by `validate`."""

from __future__ import annotations

import base64
import re
import struct
import zlib
from pathlib import Path

import pytest

from research_buddy.commands.build import perform_build_md
from research_buddy.sanitize_html import sanitize_html
from research_buddy.validator_md import validate_md


def _png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + crc

    header = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    pixels = chunk(b"IDAT", zlib.compress(b"\0\xff\0\0"))
    return b"\x89PNG\r\n\x1a\n" + header + pixels + chunk(b"IEND", b"")


PNG = _png()
PNG_URI = "data:image/png;base64," + base64.b64encode(PNG).decode()


def _project(tmp_path: Path, body: str) -> Path:
    md = tmp_path / "p" / "source" / "d_v1.0.md"
    (md.parent / "img").mkdir(parents=True)
    (md.parent / "img" / "a b.png").write_bytes(PNG)
    (tmp_path / "p" / "root.png").write_bytes(PNG)
    (tmp_path / "outside.png").write_bytes(PNG)
    (md.parent / "notes.txt").write_text("SECRET")
    md.write_text(
        "---\ndoc_format_version: 2\nresearch_buddy_version: '3.0'\nversion: '1.0'\n"
        "date: '2026-01-01'\nfile_name: d\ntitle: T\nagent_state: ready\n"
        "language: {code: en, label: English}\nproject: {domain: demo}\n---\n\n"
        f"## A\n\n{body}\n",
        encoding="utf-8",
    )
    return md


def _build(md: Path) -> str:
    root = md.parent.parent
    assert perform_build_md(md, root) == 0
    return (root / "d.html").read_text(encoding="utf-8")


def _warnings(md: Path) -> list[str]:
    return [i.message for i in validate_md(md) if i.code == "image-not-displayed"]


@pytest.mark.parametrize(
    "body",
    [
        "![x](img/a%20b.png)",
        "![x](<img/a b.png>)",
        "![x](root.png)",
        '<img src="img/a b.png">',
        f"![x]({PNG_URI})",
        '<svg><image href="root.png"/></svg>',
        '<svg><image xlink:href="root.png"/></svg>',
        "```rb-cards\n- title: c\n  body: '![x](root.png)'\n```",
    ],
)
def test_image_is_embedded(tmp_path: Path, body: str) -> None:
    md = _project(tmp_path, body)
    html = _build(md)
    assert re.search(rf'(src|href)="{re.escape(PNG_URI)}"', html)
    assert _warnings(md) == []


@pytest.mark.parametrize(
    ("src", "reason"),
    [
        ("https://example.com/a.png", "web images"),
        ("//example.com/a.png", "web images"),
        ("../../outside.png", "outside the project"),
        ("notes.txt", "not an image type"),
        ("gone.png", "not found"),
        ("a%00.png", "unusable path"),
    ],
)
def test_other_images_are_reported_not_embedded(tmp_path: Path, src: str, reason: str) -> None:
    md = _project(tmp_path, f"intro\n\n![x]({src})")
    (message,) = _warnings(md)
    assert reason in message
    html = _build(md)
    assert "SECRET" not in html
    assert f'<img src="{src}"' in html


@pytest.mark.parametrize("mime", ["svg+xml", "avif"])
def test_markdown_data_uri_images_are_kept(tmp_path: Path, mime: str) -> None:
    uri = f"data:image/{mime};base64,AAAA"
    assert f'<img src="{uri}"' in _build(_project(tmp_path, f"![x]({uri})"))


def test_symlink_out_of_the_project_is_not_followed(tmp_path: Path) -> None:
    md = _project(tmp_path, "![x](link.png)")
    (md.parent / "link.png").symlink_to(tmp_path / "outside.png")
    assert "outside the project" in _warnings(md)[0]
    assert PNG_URI not in _build(md)


def test_large_image_is_mentioned(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    md = _project(tmp_path, "![x](big.png)")
    (md.parent / "big.png").write_bytes(PNG + b"\0" * 1_500_000)
    _build(md)
    assert "big.png adds 1.5 MB" in capsys.readouterr().out


@pytest.mark.parametrize(
    "html",
    [
        '<img src="data:text/html,x">',
        '<img src=" d\nata:text/html,x">',
        f'<a href="{PNG_URI}">x</a>',
        '<a href="\tDATA:text/html,x">x</a>',
        '<svg><image href="data:text/html,x"/><use xlink:href="data:image/svg+xml,x"/></svg>',
    ],
)
def test_data_uris_survive_only_as_image_sources(html: str) -> None:
    assert "data:" not in sanitize_html(html).lower().replace("\n", "")
