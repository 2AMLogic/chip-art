#!/usr/bin/env python3
"""Run the process's complete PDK DRC suite on a macro and its empty control.

    scripts/pdk_drc.py art/owl/build/gf180_chip_art__owl_140.gds
    scripts/pdk_drc.py art/metal_steps/build/sky130A_steps.gds

The build JSON selects the process. Legacy reports and standalone GDS default
to gf180mcuD; --process selects the runset for a standalone GDS. PDK_ROOT
holds the Ciel gf180 install, IHP_PDK_ROOT the pinned IHP-Open-PDK checkout,
and SKY130_PDK_ROOT a directory holding the pinned checkouts the installed
sky130A takes its KLayout files from (see SKY130 below).

Only the process's listed whole-die rules may be explained by findings on
an empty cell with identical boundary and metal-fill exclusion geometry.
All other findings on either layout fail, as does any excess over the control.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from gf180_chip_art.process import DEFAULT_PROCESS, Process

REPO_ROOT = Path(__file__).resolve().parents[1]
DECK = Path("gf180mcuD/libs.tech/klayout/tech/drc/gf180mcu.drc")
VARIANT = "D"
DIE_RULES = frozenset({"DCF.1a", "DCF.1b", "M1.4", "M2.4", "M3.4", "M4.4", "M5.4", "MT.3", "PL.8"})


@dataclass(frozen=True)
class Runset:
    name: str
    variant: str
    deck: Path
    die_rules: frozenset[str]
    pdk_env: str  # prefix of the installation root and CI commit variables
    extra_decks: tuple[Path, ...] = ()
    switches: tuple[str, ...] = ()  # -rd arguments the deck's rule groups are chosen with
    commit_env: str = ""  # the CI variable holding the commit the ledger binds to, if not <pdk_env>_COMMIT

    @cached_property
    def geometry(self) -> Process:
        return Process.load(self.name)

    @property
    def pin_key(self) -> str:
        return self.commit_env or self.pdk_env + "_COMMIT"

    def deck_fields(self) -> dict:
        """What a ledger record says about the runset, compared field for field
        with a live run."""
        fields = {"deck": self.deck.as_posix(), "variant": self.variant}
        if self.extra_decks:
            fields["extra_decks"] = [path.as_posix() for path in self.extra_decks]
        if self.switches:
            fields["switches"] = list(self.switches)
        return fields


GF180 = Runset(DEFAULT_PROCESS, VARIANT, DECK, DIE_RULES, "PDK")


def ihp_runset(name: str, rules: set[str]) -> Runset:
    drc = Path(f"ihp-{name}/libs.tech/klayout/tech/drc")
    return Runset(name, name, drc / f"ihp-{name}.drc", frozenset(rules), "IHP_PDK",
                  tuple(drc / "rule_decks" / f"{deck}.drc"
                        for deck in ("antenna", "density", f"{name}_maximal")))


# Global minimum density only: Activ, GatPoly, ordinary and thick metals.
# Local density windows and maximum density rules are always charged in full.
IHP_MIN_DENSITY = {"AFil.g", "GFil.g", "M1.j", "M2.j", "M3.j", "M4.j", "TM1.c"}

# sky130A: the magic-rules deck open_pdks installs as sky130A's own, from the
# pinned mpw_precheck checkout under SKY130_PDK_ROOT, beside the open_pdks and
# sky130_klayout_pdk checkouts at the commits its reference file names (the
# magic technology the fill blocks are read back by, and the d25 view and cross
# section the optical facts come from). Every rule group runs.
# The deck has no density or coverage rule and leaves the control's own layers,
# the PR boundary (235/4) and the fill blocks (67/98 to 72/98), unchecked: the
# empty control must be clean and no artwork finding is excused. floating_met
# stays off, the deck's default: artwork metal is floating by design, and that
# switch would flag every shape of it. seal has no default, and the deck runs
# the seal-ring rules unless it is given as false.
SKY130_PRECHECK = Path("mpw_precheck")
SKY130_SWITCHES = ("feol=true", "beol=true", "offgrid=true", "floating_met=false", "seal=false", "sram_exclude=false")
SKY130 = Runset("sky130A", "A", SKY130_PRECHECK / "checks/tech-files/sky130A_mr.drc", frozenset(), "SKY130_PDK",
                switches=SKY130_SWITCHES, commit_env="SKY130_PRECHECK_COMMIT")

RUNSETS = {r.name: r for r in (GF180, ihp_runset("sg13cmos5l", IHP_MIN_DENSITY),
                               ihp_runset("sg13g2", IHP_MIN_DENSITY | {"M5.j", "TM2.c"}), SKY130)}


def runset_for(gds: Path, requested: str | None = None) -> Runset:
    report = gds.with_suffix(".json")
    if report.is_file():
        name = json.loads(report.read_text()).get("process", DEFAULT_PROCESS)
        if requested is not None and name != requested:
            raise ValueError(f"{report}: built for {name}, requested DRC for {requested}")
    else:
        name = requested or DEFAULT_PROCESS
    if name not in RUNSETS:
        raise ValueError(f"{gds}: no pinned DRC runset for process {name!r}")
    return RUNSETS[name]


def read_report(report: Path) -> tuple[Counter, dict]:
    """Per-rule finding counts, and each rule's description, from a .lyrdb."""
    root = ET.parse(report).getroot()
    if root.tag != "report-database" or root.find("items") is None or root.find("categories/category") is None:
        raise ValueError(f"{report}: incomplete KLayout report")
    counts = Counter(item.findtext("category").strip("'") for item in root.iter("item"))
    desc = {c.findtext("name").strip("'"): " ".join((c.findtext("description") or "").split())
            for c in root.iter("category") if c.findtext("name")}
    return counts, desc


def run_deck(deck: Path, gds: Path, report: Path, switches=(f"variant={VARIANT}",)) -> tuple[Counter, dict]:
    cmd = ["klayout", "-b", "-zz", "-r", str(deck),
           "-rd", f"input={gds}", "-rd", f"report={report}",
           *(arg for value in switches for arg in ("-rd", value)), "-rd", "run_mode=flat"]
    report.unlink(missing_ok=True)
    print(" ".join(cmd), flush=True)
    proc = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL)
    if proc.returncode != 0 or not report.exists():
        raise SystemExit(f"DRC run failed on {gds.name} (exit {proc.returncode})")
    return read_report(report)


def deck_runs(runset: Runset, pdk_root: Path, report: Path) -> list[tuple[Path, Path, tuple[str, ...]]]:
    """Every deck the runset runs on one GDS: its path, the report it writes
    and the switches it takes. The IHP runsets take the same rule files and
    defaults as the PDK's single-worker run_drc.py with antenna checking
    enabled; the others take their one deck."""
    if not runset.extra_decks:
        return [(pdk_root / runset.deck, report, runset.switches or (f"variant={VARIANT}",))]
    name = runset.name
    deck = pdk_root / runset.deck
    drc_rules = deck.parent / "rule_decks" / f"{name}_tech_default.json"
    tech_rules = deck.parents[2] / f"python/{name}_pycell_lib/{name}_tech_mod.json"
    switches = (f"drc_json_default={drc_rules}", f"drc_json={tech_rules}",
                "density_sanity=true", "threads=1", f"log={os.devnull}")
    return [(pdk_root / path, report if path == runset.deck else report.with_suffix(f".{path.stem}.lyrdb"), switches)
            for path in (runset.deck, *runset.extra_decks)]


def run_suite(runset: Runset, pdk_root: Path, gds: Path, report: Path) -> tuple[Counter, dict]:
    # Keep every report and require success from every invocation before
    # combining the counts.
    counts, descriptions = Counter(), {}
    for deck, out, switches in deck_runs(runset, pdk_root, report):
        found, desc = run_deck(deck, gds, out, switches)
        counts.update(found)
        descriptions.update(desc)
    return counts, descriptions


def boundary_regions(layout, geometry: Process) -> dict:
    """The PR boundary and fill markers actually drawn in the GDS, including child cells."""
    from klayout import db

    regions = {}
    for pair in (geometry.pr_boundary, *geometry.fill_exclusion, *geometry.nofill_layers.values()):
        index = layout.find_layer(*pair)
        if index is not None:
            region = db.Region(layout.top_cell().begin_shapes_rec(index))
            if not region.is_empty():
                regions[pair] = region
    return regions


def control_for(gds: Path, out: Path, process: str = DEFAULT_PROCESS) -> str:
    """Write an empty cell with the artwork's boundary layers and return its name."""
    from klayout import db

    src = db.Layout()
    src.read(str(gds))
    top = src.top_cell()
    ly = db.Layout()
    ly.dbu = src.dbu
    c = ly.create_cell(top.name)
    geometry = RUNSETS[process].geometry
    regions = boundary_regions(src, geometry)
    if geometry.pr_boundary not in regions:
        raise ValueError(f"{gds}: missing {process} PR boundary on {geometry.pr_boundary}")
    for pair, shapes in regions.items():
        c.shapes(ly.layer(*pair)).insert(shapes)
    ly.write(str(out))
    return top.name


def verdict(art: Mapping[str, int], ctl: Mapping[str, int], die_rules=DIE_RULES) -> tuple[Counter, list[str]]:
    """The findings the artwork is answerable for, per rule, and the rules
    beyond ``DIE_RULES`` that the control fires."""
    hard = Counter()
    for rule, n in art.items():
        if rule in die_rules:
            n -= ctl.get(rule, 0)
        if n > 0:
            hard[rule] = n
    unexpected = sorted(rule for rule, n in ctl.items() if n > 0 and rule not in die_rules)
    return hard, unexpected


def summary_inputs(gds: Path, pdk_root: Path, runset: Runset) -> dict:
    if runset.extra_decks or runset == SKY130:
        # Bind evidence to the installed sources, independently of the CI pin.
        checkout = pdk_root if runset.extra_decks else pdk_root / runset.deck.parts[0]
        commit = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
        paths = ([f"ihp-{runset.name}/libs.tech/klayout"] if runset.extra_decks
                 else [Path(*runset.deck.parts[1:]).as_posix()])  # the deck, as the checkout names it
        subprocess.run(["git", "-C", checkout, "diff", "--quiet", "HEAD", "--", *paths], check=True)
    else:
        metadata = json.loads((pdk_root / "gf180mcuD/.config/nodeinfo.json").read_text())
        commit = metadata["commit"]["open_pdks"]
    version = subprocess.run(["klayout", "-v"], check=True, text=True, capture_output=True)
    return {
        "gds": Path(os.path.relpath(gds, REPO_ROOT)).as_posix(),
        "sha256": hashlib.sha256(gds.read_bytes()).hexdigest(),
        "pdk_commit": commit,
        "klayout_version": version.stdout.strip().removeprefix("KLayout "),
        **runset.deck_fields(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the process DRC suite on a GDS and its empty control.")
    parser.add_argument("gds", type=Path)
    parser.add_argument("--process", choices=RUNSETS, help="process for a standalone GDS")
    parser.add_argument("--summary", type=Path, metavar="JSONL",
                        help="append the result and toolchain provenance to a JSON Lines file")
    args = parser.parse_args()
    gds = args.gds.resolve()
    runset = runset_for(gds, args.process)
    die_rules = runset.die_rules
    pdk_root = Path(os.environ[runset.pdk_env + "_ROOT"]).resolve()
    if args.summary:
        provenance = summary_inputs(gds, pdk_root, runset)
    with tempfile.TemporaryDirectory() as tmp:
        ctl_gds = Path(tmp) / gds.name
        top_cell = control_for(gds, ctl_gds, runset.name)
        art, desc = run_suite(runset, pdk_root, gds, gds.with_suffix(".drc.lyrdb"))
        ctl, ctl_desc = run_suite(runset, pdk_root, ctl_gds, Path(tmp) / "control.lyrdb")
    hard, unexpected = verdict(art, ctl, die_rules)
    for rule, n in sorted(hard.items()):
        print(f"  {rule}: {n}  -- {desc.get(rule, '')}")
    for rule in unexpected:
        print(f"  {rule}: {ctl[rule]} on the empty control, not a whole-die fill or coverage rule"
              f"  -- {desc.get(rule) or ctl_desc.get(rule, '')}")
    explained = {r: n for r, n in ctl.items() if n > 0 and r in die_rules}
    if explained:
        print("  also on the empty control (die-level fill and coverage rules): "
              + ", ".join(f"{r} x{n}" for r, n in sorted(explained.items())))
    total = sum(hard.values())
    summary = f"{gds.name}: {total} violation(s) caused by the artwork"
    if unexpected:
        summary += f", and {len(unexpected)} unexpected rule(s) on the empty control"
    print(summary)
    clean = total == 0 and not unexpected
    if args.summary:
        row = {
            **provenance, "top_cell": top_cell, "die_rules": sorted(die_rules),
            "artwork_counts": {**dict.fromkeys(die_rules, 0), **art},
            "control_counts": {**dict.fromkeys(die_rules, 0), **ctl},
            "artwork_violations": total, "unexpected_control_rules": unexpected,
            "verdict": "clean" if clean else "failed",
        }
        with args.summary.open("a", encoding="utf-8") as ledger:
            ledger.write(json.dumps(row, sort_keys=True) + "\n")
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
