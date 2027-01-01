"""Match the shipped sky130A description to the pinned files it was read from.

Set SKY130_PDK_ROOT to a directory holding three Git checkouts, each at the
commit the CI workflow pins: ``mpw_precheck`` (the magic-rules deck open_pdks
installs as sky130A's own), ``sky130_klayout_pdk`` (the 2.5D view and the cross
section) and ``open_pdks`` (the magic technology file that reads the fill
blocks back, and the reference file naming the other two commits). CI supplies
them; locally the test skips without them.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from klayout import db

from gf180_chip_art.legalize import violations
from gf180_chip_art.process import Process

REPO = Path(__file__).resolve().parents[1]
CHECKOUTS = {"SKY130_PRECHECK_COMMIT": "mpw_precheck", "SKY130_KLAYOUT_COMMIT": "sky130_klayout_pdk",
             "SKY130_OPDKS_COMMIT": "open_pdks"}
METALS = ("met1", "met2", "met3", "met4", "met5")


def _ci_pins() -> dict[str, str]:
    return yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text())["env"]


def _pinned_root() -> Path:
    """SKY130_PDK_ROOT, each checkout at the workflow's pin."""
    root = os.environ.get("SKY130_PDK_ROOT")
    if root is None:
        pytest.skip("set SKY130_PDK_ROOT to the three pinned sky130 checkouts")
    pins = _ci_pins()
    for pin, checkout in CHECKOUTS.items():
        head = subprocess.check_output(["git", "-C", str(Path(root) / checkout), "rev-parse", "HEAD"], text=True)
        assert head.strip() == pins[pin], checkout
    return Path(root)


@pytest.fixture(scope="module")
def sky130():
    root = _pinned_root()
    return Process.load("sky130A"), root


def test_the_pins_are_the_commits_open_pdks_references(sky130):
    """open_pdks' sky130 reference file names the deck's and the KLayout
    setup's commits; the workflow pins those, so the three checkouts are the
    KLayout and magic files one open_pdks revision installs as sky130A."""
    _, root = sky130
    reference = (root / "open_pdks/sky130/sky130.json").read_text()
    pins = _ci_pins()
    for key, pin in (("precheck_sky130", "SKY130_PRECHECK_COMMIT"), ("klayout_sky130", "SKY130_KLAYOUT_COMMIT")):
        assert re.search(rf'"{key}": "([0-9a-f]{{40}})"', reference)[1] == pins[pin]
    assert pins["SKY130_OPDKS_COMMIT"] == "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7"


def test_sky130_rules_layer_map_and_grid(sky130):
    proc, root = sky130
    deck = (root / "mpw_precheck/checks/tech-files/sky130A_mr.drc").read_text()
    tech = root / "sky130_klayout_pdk/tech/sky130"
    assert re.search(r"AL = true # do not change\nCU = false # do not change\n.*\nbackend_flow = AL\n", deck)
    # Database unit: the KLayout technology; grid: the deck's off-grid group.
    assert proc.dbu_um == float(re.search(r"<dbu>([\d.]+)</dbu>", (tech / "sky130.lyt").read_text())[1])
    for n in range(1, 6):
        assert proc.grid_um == float(re.search(rf"^\s*m{n}\.ongrid\(([\d.]+)\)", deck, re.M)[1])
    # The generator's restriction, not the deck's: see the angle tests below.
    assert proc.legal_angles == (0, 45, 90, 135)
    for n, name in enumerate(METALS, 1):
        layer, datatype = map(int, re.search(rf'^m{n}_wildcard = "(\d+)/(\d+)"$', deck, re.M).groups())
        assert proc.layers[name].gds == (layer, datatype)
        assert f'm{n} = polygons(m{n}_wildcard)' in deck
        assert f"met{n} = input({layer}, {datatype})" in (tech / "d25/sky130.lyd25").read_text()
    assert list(proc.layers) == list(METALS)
    boundary = re.search(r"prBoundary\.boundary - (\d+)/(\d+)", (tech / "sky130.lyp").read_text())
    assert proc.pr_boundary == (int(boundary[1]), int(boundary[2]))


# DR-0004: outlines in um, and whether the deck's mN_angle rules flag them.
CORNERS = {
    "turned_square": ([(6, 2), (10, 5), (7, 9), (3, 6)], False),  # 90 degree corners, edges at 36.87 and 126.87
    "corner_31": ([(1, 1), (11, 1), (11, 7)], True),
    "corner_45": ([(1, 1), (11, 1), (11, 11)], False),
    "notch_24": ([(0, 0), (40, 0), (40, 40), (18, 40), (14, 21), (10, 40), (0, 40)], False),  # sharp, but not an outside corner
}


def _outline(name: str) -> db.Region:
    return db.Region(db.DPolygon([db.DPoint(x, y) for x, y in CORNERS[name][0]]).to_itype(0.001))


def test_the_generator_refuses_edges_off_the_four_directions():
    """The turned square breaks no other rule, so the edge check alone flags it."""
    proc = Process.load("sky130A")
    square = _outline("turned_square")
    upright = db.Region(db.Box(0, 0, 5000, 5000))
    assert square.area() == upright.area()
    for name in METALS:
        assert violations(upright, proc.layer(name)).is_empty(), name
        assert violations(square, proc.layer(name)).count() == 1, name


@pytest.mark.parametrize("name", CORNERS)
def test_the_deck_checks_corners_and_not_edge_directions(sky130, name, tmp_path, monkeypatch):
    """The deck's "non 45 degree angle" rules flag outside corners sharper than
    45 degrees. The turned square passes the whole deck."""
    if shutil.which("klayout") is None:
        pytest.skip("the klayout binary runs the pinned deck")
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    import pdk_drc

    proc, root = sky130
    layout = db.Layout()
    layout.dbu = proc.dbu_um
    cell = layout.create_cell(name)
    for metal in METALS:
        cell.shapes(layout.layer(*proc.layers[metal].gds)).insert(_outline(name))
    gds = tmp_path / f"{name}.gds"
    layout.write(str(gds))
    (deck, report, switches), = pdk_drc.deck_runs(pdk_drc.SKY130, root, gds.with_suffix(".lyrdb"))
    counts, listed = pdk_drc.run_deck(deck, gds, report, switches)
    rules = {f"m{n}_angle" for n in range(1, 6)}
    assert rules <= set(listed)
    assert rules & set(counts) == (rules if CORNERS[name][1] else set())
    if name == "turned_square":
        assert not counts


def test_sky130_rules_are_the_decks(sky130):
    proc, root = sky130
    deck = (root / "mpw_precheck/checks/tech-files/sky130A_mr.drc").read_text()
    for n, name in enumerate(METALS, 1):
        lay = proc.layers[name]
        assert lay.min_width == float(re.search(rf"^\s*m{n}\.width\(([\d.]+), euclidian\)", deck, re.M)[1])
        assert lay.min_space == float(re.search(rf"^\s*(?:non_huge_)?m{n}\.space\(([\d.]+), euclidian\)", deck, re.M)[1])
        assert lay.min_area == float(re.search(rf"^\s*m{n}\.with_area\(0\.\.([\d.]+)\)", deck, re.M)[1])
        assert lay.display_name == name and lay.material == "Al"
        huge = re.search(rf"huge_m{n} = m{n}\.sized\((-?[\d.]+)\)\.sized\((-?[\d.]+)\)", deck)
        if huge:  # m1.3ab, m2.3ab, m3.3cd, m4.5ab: around a metal that holds a 3 x 3 um square
            assert huge[1] == "-" + huge[2] and proc.wide_um == 2 * float(huge[2])
            to_others = re.search(rf"(?<!non_)huge_m{n}\.separation\(non_huge_m{n}, ([\d.]+), euclidian\)", deck)[1]
            between = re.search(rf"(?<!non_)huge_m{n}\.space\(([\d.]+), euclidian\)", deck)[1]
            assert lay.wide_space == float(to_others) == float(between)
        else:  # met5 has no wide rule
            assert name == "met5" and lay.wide_space == lay.min_space and f"huge_m{n}" not in deck
    # The Al flow the deck fixes has no unslotted-width rule: every slotting
    # check sits in a Cu-flow block, so the description's limit is never reached.
    lines = deck.splitlines()
    for i, line in enumerate(lines):
        if "after slotting" in line:
            indent = len(line) - len(line.lstrip())
            enclosing = next(l for l in reversed(lines[:i]) if l.strip().startswith("if ") and len(l) - len(l.lstrip()) < indent)
            assert "= CU" in enclosing, enclosing
    assert proc.max_unslotted_um >= 1000.0
    # No density or coverage rule: every "with_area" in the deck is a minimum area of a shape or hole.
    assert not re.search(r"density|coverage", deck, re.I)
    # Artwork metal is floating by design: the floating-metal switch is off unless asked for.
    assert re.search(r'if not defined\? \$floating_met\s*\n\s*\$floating_met = "false"', deck)
    # DR-0004 D3: every other switch defaults to off too, but seal has no default, and the deck reads that as on.
    defaults = dict(re.findall(r'^if not defined\? \$(\w+)\s*\n\s*\$\1 = "(\w+)"', deck, re.M))
    assert defaults == dict.fromkeys(("feol", "beol", "offgrid", "floating_met", "sram_exclude"), "false")
    assert re.search(r'^if \$seal == "0" \|\| \$seal == "false"\n\s*SEAL = false\nelse\n\s*SEAL = true', deck, re.M)
    # D4: the deck leaves the control's layers, the boundary and the fill blocks, unchecked.
    assert not re.search(r"\b(?:235\s*[,/]\s*4|6[7-9]\s*[,/]\s*98|7[0-2]\s*[,/]\s*98)\b", deck)


def test_sky130_fill_blocks_and_outline_are_what_magic_reads_back(sky130):
    """The fill exclusion is the alternate fill-block purpose (/98) on li1 and
    every metal, which magic's GDS input reads as its obstruction types, and
    the outline is prBoundary.boundary."""
    proc, root = sky130
    gds_tech = (root / "open_pdks/sky130/magic/sky130gds.tech").read_text()
    tech = (root / "open_pdks/sky130/magic/sky130.tech").read_text()
    bound = re.search(r"^\s*calma BOUND\s+(\d+) (\d+)$", gds_tech, re.M)
    assert (bound[1], bound[2]) == ("235", "4")
    assert proc.pr_boundary == (235, 4)
    assert proc.fill_exclusion == tuple((layer, 98) for layer in range(67, 73))
    names = (("LI", "LI"), ("M1", "MET1"), ("M2", "MET2"), ("M3", "MET3"), ("M4", "MET4"), ("M5", "MET5"))
    for (layer, datatype), (short, magic) in zip(proc.fill_exclusion, names):
        assert datatype == 98
        assert re.search(rf"^\s*calma ALT{magic}BLOCK {layer} 98$", gds_tech, re.M)
        assert re.search(rf"^\s*layer {magic}BLOCK {magic}BLOCK,ALT{magic}BLOCK", gds_tech, re.M)
        obs = "obs" + short.lower()
        assert re.search(rf"^\s*layer FILLOBS{short} fillblock,{obs}$", tech, re.M)
        assert re.search(rf"^\s*obstypes\s+.*\b{obs}\b", tech, re.M)
    assert re.search(r"^\s*-block\s+fillblock$", tech, re.M)


def test_sky130_stack_comes_from_the_cross_section(sky130):
    proc, root = sky130
    xs = (root / "sky130_klayout_pdk/tech/sky130/xsect/sky130.xs").read_text()
    values = {name: expr for name, expr in re.findall(r"^(\w+) = ([\w.\s+*-]+)$", xs, re.M)
              if name.endswith(("_thickness", "_bottom"))}

    def value(name, seen=()):
        assert name not in seen
        expr = re.sub(r"[A-Za-z_]\w*", lambda m: repr(value(m[0], seen + (name,))) if m[0] in values else m[0], values[name])
        assert re.fullmatch(r"[\d.\s+*-e]+", expr), (name, expr)
        return float(eval(expr))

    for n, name in enumerate(METALS, 1):
        lay = proc.layers[name]
        assert f"m_m{n} = mask(met{n}).grow(m{n}_thickness)" in xs
        assert lay.thickness == value(f"m{n}_thickness")
        assert lay.z_top == pytest.approx(value(f"m{n}_bottom") + value(f"m{n}_thickness"))
    # The last dielectric is planarised to the bottom of met5, which sits on it.
    assert "planarize(into: m_ild, to: m5_bottom)" in xs
    assert proc.surface_z_um == pytest.approx(value("m5_bottom")) == pytest.approx(
        proc.layer("met5").z_top - proc.layer("met5").thickness)
    assert proc.substrate == "Si"
    # One passivation film, 600 nm, taken as oxide with no nitride above it; the polyimide is not modelled.
    assert re.findall(r"^(\w*pass\w*_thickness) = ", xs, re.M) == ["passv_thickness"]
    assert proc.passivation_nm == (1000.0 * value("passv_thickness"), 0.0)
    assert re.search(r"^pi_thickness = ", xs, re.M) and 'm_passv = deposit(passv_thickness, passv_thickness' in xs
    report = json.loads((REPO / "art/metal_steps/build/sky130A_steps.json").read_text())
    assert list(proc.passivation_nm) == report["passivation_assumed_nm"]
