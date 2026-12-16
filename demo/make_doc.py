"""Build the demo research document: v1.0 (session zero), v1.1 and v1.2 (one topic each).

In real use an AI chatbot writes these files. The demo needs them offline, so this fills
the placeholders deterministically with invented sample research, then runs the real
`research-buddy bump`, `validate` and `build` commands on them. Usage: make_doc.py <out-dir>
"""

import re
import shutil
import subprocess
import sys
from importlib import resources
from pathlib import Path

out = Path(sys.argv[1]).resolve()
shutil.rmtree(out, ignore_errors=True)
CLI = str(Path(sys.executable).with_name("research-buddy"))


def run(*args: str, cwd: Path) -> None:
    subprocess.run([CLI, *args], cwd=cwd, check=True, stdout=subprocess.DEVNULL)


def replace_all(text: str, pairs: dict[str, str]) -> str:
    """Fill placeholders in the document proper, never in the framework's template examples."""
    cut = text.index("\n## Project Specification\n")
    head, tail = text[:cut], text[cut:]
    for old, new in pairs.items():
        if old not in tail:
            if old in head and old.startswith("{{"):
                head = head.replace(old, new, 1)  # title block sits above the cut
                continue
            raise SystemExit(f"missing placeholder: {old[:60]}")
        tail = tail.replace(old, new, 1)
    return head + tail


# ---------------------------------------------------------------- v1.0: session zero
text = resources.files("research_buddy").joinpath("starter.md").read_text("utf-8")
fm = {
    "agent_state: needs_session_zero": "agent_state: ready",
    "version: null": 'version: "1.0"',
    "date: null": 'date: "2026-10-12"',
    "file_name: null": 'file_name: "heat-pumps"',
    "title: null": 'title: "Heat pumps"',
    "  domain: null": '  domain: "Retrofitting a heat pump into a pre-1950 house"',
    "  deliverable_type: null": "  deliverable_type: plan",
    "  final_goal: null": '  final_goal: "A go/no-go decision and sizing plan for one house"',
    "  timing: null": '  timing: "none"',
    "  validation_gate: null": '  validation_gate: "Two independent Tier-1 sources agree"',
    "    tier_1: null": '    tier_1: "Building-physics journals; national energy agencies"',
    "    tier_2: null": '    tier_2: "Manufacturer datasheets; installer handbooks"',
    "    discovery: null": '    discovery: "Forums and blogs (leads only)"',
}
head, body = text.split("\n---\n", 1)
for old, new in fm.items():
    head = re.sub(rf"^{re.escape(old)}\b.*$", new, head, count=1, flags=re.M)
text = head + "\n---\n" + body

for old, new in {"{{title}}": "Heat pumps", "{{version}}": "1.0", "{{date}}": "2026-10-12"}.items():
    text = text.replace(old, new)
text = replace_all(
    text,
    {
        "- **Domain:** {{project.domain}}": "- **Domain:** Retrofitting a heat pump into a pre-1950 house",
        "{{project.deliverable_type}}": "plan",
        "{{project.final_goal}}": "A go/no-go decision and sizing plan for one house",
        "{{project.timing}}": "none",
        "{{project.validation_gate}}": "Two independent Tier-1 sources agree",
        "{{project.source_tiers.tier_1}}": "Building-physics journals; national energy agencies",
        "{{project.source_tiers.tier_2}}": "Manufacturer datasheets; installer handbooks",
        "{{project.source_tiers.discovery}}": "Forums and blogs (leads only)",
        "{{project.domain_rules}}": (
            "- Every capacity claim names the outdoor design temperature it holds at.\n"
            "- Prefer measured field data over manufacturer test-lab figures."
        ),
        "{{queue.row1.topic}}": "Radiator sizing",
        "{{queue.row1.objective}}": "Can the existing radiators deliver the design heat load at a 45 C flow?",
        "{{Why this project exists, what it aims to deliver, why this initial structure.}}": (
            "Decide whether a heat pump suits one pre-1950 house, and size it if so."
        ),
        "{{What was set up: domain, tiers, initial queue, section structure, domain rules.}}": (
            "Domain, source tiers and a first queue of three topics were set up."
        ),
    },
)
queue_old = "| Q-001 | Radiator sizing | Can the existing radiators deliver the design heat load at a 45 C flow? |\n"
text = text.replace(
    queue_old,
    queue_old
    + "| Q-002 | Cold-weather efficiency | What seasonal COP do field trials measure for air-source units at -5 C? |\n"
    + "| Q-003 | Noise and siting | Which noise limit and set-back rules apply to an outdoor unit? |\n",
    1,
)
src = out / "v1.0" / "source"
src.mkdir(parents=True)
(src / "heat-pumps_v1.0-source.md").write_text(text, "utf-8")

# ---------------------------------------------------------------- one research turn
RULES_END = "<!-- @end: rules -->"
DA_END = "<!-- @end: discarded -->"


def rule(rid: str, tags: str, force: str, ver: str, date: str, t1: list[str], body: str) -> str:
    ev = "\n".join(f'    - "{s}"' for s in t1)
    tag_list = ", ".join(tags.split())
    tag_chips = " ".join(f"[{t}]" for t in tags.split())
    return (
        f'<!-- @rule: {rid} -->\n<a id="{rid.lower()}"></a>\n\n```yaml rule\nid: {rid}\n'
        f'status: VALIDATED\nforce: {force}\ntags: [{tag_list}]\nadopted_in: "{ver}"\n'
        f'last_verified: "{date}"\nevidence:\n  tier1:\n{ev}\n  tier2: []\n```\n\n'
        f"**{rid} {tag_chips} VALIDATED {force}.** {body}\n\n"
    )


def da(did: str, title: str, why: str, ver: str, by: str) -> str:
    return (
        f'<!-- @da: {did} -->\n<a id="{did.lower()}"></a>\n\n'
        f"**{did}.** {title} Rationale: {why}. Rejected in: {ver}. Superseded by: {by}.\n\n"
    )


def turn(prev: str, new: str, qid: str, date: str, spec: dict) -> None:
    pdir = out / f"v{prev}" / "source"
    ndir = out / f"v{new}" / "source"
    ndir.mkdir(parents=True)
    run("bump", f"heat-pumps_v{prev}-source.md", qid, "--apply", cwd=pdir)
    produced = pdir / f"heat-pumps_v{new}-source.md"
    t = produced.read_text("utf-8")
    produced.unlink()
    t = re.sub(r'^date: ".*"$', f'date: "{date}"', t, count=1, flags=re.M)
    t = t.replace("2026-12-16", date)
    t = replace_all(
        t,
        {
            "{{Decision / finding}}": spec["finding"],
            "{{Hypotheses, PASS metric, FAIL/REJECT metric — written before consulting sources.}}": spec[
                "prereg"
            ],
            "| {{H1}} | {{PASS and FAIL/REJECT metrics}} | {{VALIDATED / PROPOSED / REJECTED}} | {{Tier-1 citation}} |": spec[
                "hyp"
            ],
            "| {{...}} | {{...}} | {{...}} | {{...}} |": spec["sources"],
            "{{Bulleted list; link each adopted rule by ID, e.g. R-XXX-N.}}": spec["adopted"],
            "{{Bulleted list; link each DA by ID, e.g. DA-XXX.}}": spec["rejected"],
            "{{Per submitted source, by label: main claims; ≥3-source verification; agreements / disagreements / unverifiables; incorporate-or-discard with rationale.}}": spec[
                "second"
            ],
            "{{Which sections this write touched and why.}}": spec["impact"],
            "{{`research-buddy validate` output (or the mental-simulation checklist) — PASS is required before delivery.}}": "`research-buddy validate` with the prior version: PASS.",
            "- {{Sources newly cited this version: Title, Author(s), Year, Venue, URL/DOI.}}": spec[
                "refs"
            ],
            "{{summary}}": spec["summary"],
            "{{What changed in v1.1. Decisions adopted, rejected alternatives, contradiction-check result, second opinions reviewed. Closes [Q-001](#q-001).}}"
            if prev == "1.0"
            else "{{What changed in v1.2. Decisions adopted, rejected alternatives, contradiction-check result, second opinions reviewed. Closes [Q-002](#q-002).}}": spec[
                "changelog"
            ],
        },
    )
    t = t.replace(RULES_END, spec["rules"] + RULES_END, 1)
    t = t.replace(DA_END, spec["das"] + DA_END, 1)
    t = t.replace("<!-- @end: journey -->", spec["journey"] + "\n\n<!-- @end: journey -->", 1)
    (ndir / f"heat-pumps_v{new}-source.md").write_text(t, "utf-8")
    subprocess.run(
        [
            CLI,
            "validate",
            f"heat-pumps_v{new}-source.md",
            "--prior",
            str(pdir / f"heat-pumps_v{prev}-source.md"),
        ],
        cwd=ndir,
        check=True,
    )


V11 = dict(
    finding="Existing radiators cover 78% of the design load at a 45 C flow; two rooms need a larger emitter.",
    prereg=(
        "H1: the existing radiators deliver the design heat load (7.1 kW at -3 C) at a 45 C flow. "
        "PASS: every room within 90% of its load. FAIL: any room under 75%."
    ),
    hyp="| H1: radiators suffice at 45 C | PASS: all rooms >= 90% of load; FAIL: any room < 75% | PROPOSED (2 rooms fail) | Field trial summary, national energy agency, 2023 |\n| H2: two rooms need bigger emitters | PASS: rooms short by > 25% are named | VALIDATED | Radiator output correction method, building-physics journal, 2021 |",
    sources=(
        "| Radiator output at low flow temperature (correction factors) | Tier 1 | Method reproduced by hand | Used |\n"
        "| Heat-load worked example, national energy agency | Tier 1 | Matches the method above | Used |\n"
        "| Installer handbook, panel radiator tables | Tier 2 | Agrees with Tier 1 within 4% | Used |\n"
        '| Forum thread: "just run it hotter" | Discovery | Contradicts Tier 1 on comfort | Rejected |'
    ),
    adopted="- [R-RAD-1](#r-rad-1): size emitters at the design flow temperature, never the nameplate 75 C.",
    rejected="- [DA-RAD-1](#da-rad-1): raise the flow temperature to 55 C to keep the old radiators.",
    second="One chatbot second opinion, label A: agreed on the 45 C correction factor (0.55), disagreed on the living room; checked against two further sources, the living room stays short.",
    impact="Tracker, Adopted Rules, Discarded Alternatives, Session Notes, References, Changelog, Reasoning Journey.",
    refs=(
        "- Radiator output correction at reduced flow temperature, building-physics journal, 2021.\n"
        "- Heat-load calculation worked examples, national energy agency, 2022.\n"
        "- Panel radiator output tables, installer handbook, 2023."
    ),
    summary="radiators fall short in two rooms",
    changelog=(
        "Radiators deliver 78% of the design load at a 45 C flow; the living room and the "
        "back bedroom need larger emitters. Adopted [R-RAD-1](#r-rad-1); rejected "
        "[DA-RAD-1](#da-rad-1). No contradiction with earlier rules. Closes [Q-001](#q-001)."
    ),
    rules=rule(
        "R-RAD-1",
        "radiators sizing",
        "MUST",
        "v1.1",
        "2026-12-10",
        ["Low-flow radiator output, journal, 2021"],
        "Size every emitter at the design flow temperature of the heat pump, not at the nameplate 75 C rating. At a 45 C flow a standard panel radiator gives about 55% of its nameplate output.",
    ),
    das=da(
        "DA-RAD-1",
        "Raise the flow temperature to 55 C to keep the old radiators.",
        "each 5 C costs roughly 10% of heat-pump efficiency, and Tier-1 field data shows the saving does not repay it",
        "v1.1",
        "R-RAD-1",
    ),
    journey="**v1.1 — 2026-12-10.** Radiator sizing: the existing emitters are 78% adequate at 45 C, so two rooms get larger radiators instead of a hotter flow.",
)

V12 = dict(
    finding="Field trials measure a seasonal COP of 2.9 at -5 C; the sizing plan can assume 2.8.",
    prereg=(
        "H1: seasonal COP at -5 C is at least 2.5 in measured field trials. "
        "PASS: two independent Tier-1 field datasets agree within 10%. FAIL: either reports below 2.2."
    ),
    hyp="| H1: SCOP >= 2.5 at -5 C | PASS: two Tier-1 datasets within 10%; FAIL: any < 2.2 | VALIDATED (2.9 and 2.8) | Field trial summary, national energy agency, 2023 |\n| H2: test-lab COP overstates real use | PASS: gap of at least 0.3 shown | VALIDATED (gap 0.4) | Heat-pump monitoring study, building-physics journal, 2022 |",
    sources=(
        "| Field trial summary, 700 monitored homes | Tier 1 | Dataset downloaded, figures recomputed | Used |\n"
        "| Heat-pump monitoring study, 120 older homes | Tier 1 | Matches the agency within 4% | Used |\n"
        "| Manufacturer datasheet, rated COP 3.8 | Tier 2 | Test-lab conditions, not field | Context only |\n"
        '| Blog: "COP of 5 in winter" | Discovery | No method, no data | Rejected |'
    ),
    adopted="- [R-COP-1](#r-cop-1): plan with the measured field COP, not the datasheet COP.",
    rejected="- [DA-COP-1](#da-cop-1): use the manufacturer rated COP of 3.8 for the running-cost estimate.",
    second="Second opinion, label B: agreed on 2.8 as the planning value, flagged the 120-home study as older houses only; kept as it matches this house.",
    impact="Tracker, Adopted Rules, Discarded Alternatives, Session Notes, References, Changelog, Reasoning Journey.",
    refs=(
        "- Field trial summary of 700 monitored heat pumps, national energy agency, 2023.\n"
        "- Heat-pump monitoring in 120 older homes, building-physics journal, 2022.\n"
        "- Air-source unit datasheet, manufacturer, 2024 (Tier 2, context only)."
    ),
    summary="cold-weather efficiency measured",
    changelog=(
        "Measured seasonal COP is 2.9 at -5 C (two Tier-1 sources agree); planning value 2.8. "
        "Adopted [R-COP-1](#r-cop-1); rejected [DA-COP-1](#da-cop-1). It complements "
        "[R-RAD-1](#r-rad-1): the 45 C flow is what makes this COP reachable. Closes [Q-002](#q-002)."
    ),
    rules=rule(
        "R-COP-1",
        "efficiency running-cost",
        "SHOULD",
        "v1.2",
        "2026-12-16",
        [
            "Field trial summary of 700 monitored heat pumps, national energy agency, 2023",
            "Heat-pump monitoring in 120 older homes, building-physics journal, 2022",
        ],
        "Plan running costs with a seasonal COP of 2.8 at -5 C, the value two independent field datasets support. Datasheet COP figures come from test-lab conditions and run about 0.4 higher.",
    ),
    das=da(
        "DA-COP-1",
        "Use the manufacturer rated COP of 3.8 for the running-cost estimate.",
        "it is a test-lab figure; both Tier-1 field datasets measure about 1 point lower",
        "v1.2",
        "R-COP-1",
    ),
    journey="**v1.2 — 2026-12-16.** Cold-weather efficiency: measured field COP is 2.9 at -5 C, so the plan uses 2.8 and ignores the datasheet.",
)

turn("1.0", "1.1", "Q-001", "2026-12-10", V11)
turn("1.1", "1.2", "Q-002", "2026-12-16", V12)

# ---------------------------------------------------------------- build the HTML pages
for v in ("1.0", "1.1", "1.2"):
    run("build", f"heat-pumps_v{v}-source.md", cwd=out / f"v{v}" / "source")
    print(f"built v{v}")

# ---------------------------------------------------------------- real command output for the terminal scene
v11 = out / "v1.1" / "source" / "heat-pumps_v1.1-source.md"
v12 = out / "v1.2" / "source" / "heat-pumps_v1.2-source.md"


def capture(*args: str, cwd: Path) -> list[str]:
    r = subprocess.run([CLI, *args], cwd=cwd, capture_output=True, text=True)
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def clip(ln: str, n: int = 64) -> str:
    return ln if len(ln) <= n else ln[: n - 1] + "…"


ds = [
    ln
    for ln in capture("diff-summary", str(v11), str(v12), cwd=v12.parent)
    if (ln.startswith("- ") and "Version" in ln)
    or ln.startswith(("- Queue", "- Adopted", "- Discarded", "- Session", "- Append"))
]
bad = out / "bad"
bad.mkdir()
shutil.copy(v12, bad / v12.name)
run("bump", v12.name, "Q-003", "--apply", cwd=bad)
b13 = bad / "heat-pumps_v1.3-source.md"
t = b13.read_text("utf-8")
a, b = t.index("<!-- @rule: R-RAD-1 -->"), t.index("<!-- @rule: R-COP-1 -->")
b13.write_text(t[:a] + t[b:], "utf-8")  # someone deletes an adopted rule
r = subprocess.run(
    [CLI, "validate", b13.name, "--prior", v12.name], cwd=bad, capture_output=True, text=True
)
errs = [ln.strip() for ln in r.stdout.splitlines() if "[ERROR]" in ln]
errs = [e for e in errs if "anchor-removed" in e] + [e for e in errs if "broken" in e][:1]
term = ["$ research-buddy diff-summary heat-pumps_v1.1-source.md heat-pumps_v1.2-source.md"]
term += ds
term += [
    "",
    "$ research-buddy validate heat-pumps_v1.3-source.md --prior heat-pumps_v1.2-source.md",
]
term += [clip(e) for e in errs]
(out.parent / "terminal.txt").write_text("\n".join(term) + "\n", "utf-8")

# ---------------------------------------------------------------- source excerpt shown next to the page
md = v11.read_text("utf-8")
a, b = md.index("<!-- @rule: R-RAD-1 -->"), md.index("<!-- @end: rules -->")
excerpt = (
    md[a:b].strip().split("\n")[3:]
)  # from the yaml fence on: skip the marker comment and anchor
(out.parent / "rule.md").write_text(
    "\n".join(excerpt).replace("\n\n**R-RAD", "\n**R-RAD") + "\n", "utf-8"
)
print("wrote terminal.txt, rule.md")
