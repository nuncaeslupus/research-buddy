"""Stand-in for session zero: fill the bundled starter into a v1.0 source file.

In real use an AI assistant does this. The demo needs it offline, so this fills
the placeholders deterministically. Usage: session_zero.py <out-dir>
"""

import re
import sys
from importlib import resources
from pathlib import Path

out = Path(sys.argv[1])
text = resources.files("research_buddy").joinpath("starter.md").read_text("utf-8")

fm = {
    "agent_state: needs_session_zero": "agent_state: ready",
    "version: null": 'version: "1.0"',
    "date: null": 'date: "2026-10-12"',
    "file_name: null": 'file_name: "heat-pumps"',
    "title: null": 'title: "Heat pumps"',
    "  domain: null": '  domain: "Retrofitting heat pumps into pre-1950 houses"',
    "  deliverable_type: null": "  deliverable_type: plan",
    "  final_goal: null": '  final_goal: "A go/no-go decision and sizing plan for one house"',
    "  timing: null": '  timing: "none"',
    "  validation_gate: null": '  validation_gate: "Two independent Tier-1 sources agree"',
    "    tier_1: null": '    tier_1: "Peer-reviewed building-physics journals; energy agencies"',
    "    tier_2: null": '    tier_2: "Manufacturer datasheets; installer handbooks"',
    "    discovery: null": '    discovery: "Forums and blogs (leads only)"',
}
head, body = text.split("\n---\n", 1)
for old, new in fm.items():
    head = re.sub(rf"^{re.escape(old)}\b.*$", new, head, count=1, flags=re.M)
text = head + "\n---\n" + body

for old, new in {
    "{{title}}": "Heat pumps",
    "{{version}}": "1.0",
    "{{date}}": "2026-10-12",
    "{{queue.row1.topic}}": "Radiator sizing",
    "{{queue.row1.objective}}": "Can existing radiators deliver design heat load at 45 C flow?",
    "{{Why this project exists, what it aims to deliver, why this initial structure.}}": (
        "Decide whether a heat pump suits one pre-1950 house."
    ),
    "{{What was set up: domain, tiers, initial queue, section structure, domain rules.}}": (
        "Domain, source tiers and a first queue topic were set up."
    ),
}.items():
    text = text.replace(old, new)

(out / "source").mkdir(parents=True, exist_ok=True)
(out / "versions").mkdir(exist_ok=True)
(out / "source" / "heat-pumps_v1.0-source.md").write_text(text, "utf-8")
