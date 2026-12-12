#!/usr/bin/env python3
"""Fail with a non-zero exit code if the committed starter-example/*.html
files have drifted from what `research-buddy build` produces from the bundled
starters.

Mirrors `make regen-examples`: regenerates both examples into a temp dir and
byte-compares against the committed copies. Wired into CI as
`make check-examples-sync`. Makes no changes — if it fails, run
`make regen-examples` and commit the result.

Catches both content drift (a renderer/starter change that wasn't regenerated)
and version-footer drift (a version bump where the example wasn't rebuilt).
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

# (source file, committed example) — mirrors the regen-* Makefile targets.
EXAMPLES = [
    ("src/research_buddy/starter.md", "starter-example/starter-md.html"),
]


def main() -> None:
    drift: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        for source, committed in EXAMPLES:
            out = Path(td) / Path(committed).name
            subprocess.run(  # noqa: S603  fixed argv list, no shell; repo-committed paths
                [  # noqa: S607  resolves the installed console script on PATH
                    "research-buddy",
                    "build",
                    source,
                    "--output",
                    str(out),
                    "--no-versioning",
                ],
                check=True,
            )
            committed_path = Path(committed)
            if not committed_path.exists():
                drift.append(f"  - {committed} is missing")
            # Compare as UTF-8 text, not bytes: read_text() applies universal-
            # newline translation, so a Windows checkout that rewrote LF -> CRLF
            # doesn't false-positive. Real content drift (and trailing-newline
            # changes) is still caught.
            elif out.read_text(encoding="utf-8") != committed_path.read_text(encoding="utf-8"):
                drift.append(f"  - {committed} is stale")

    if drift:
        print("starter-example drift detected:", file=sys.stderr)
        for line in drift:
            print(line, file=sys.stderr)
        print("\nRun `make regen-examples` and commit the result.", file=sys.stderr)
        sys.exit(1)
    print("starter-example in sync")


if __name__ == "__main__":
    main()
