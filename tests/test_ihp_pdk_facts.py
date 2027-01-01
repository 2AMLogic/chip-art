"""Match each shipped IHP description to the files used by its pinned deck.

Set IHP_PDK_ROOT to the IHP-Open-PDK checkout. CI supplies it explicitly, so
an absent file or wrong revision there is a failure.
"""

import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml
from klayout import db

from gf180_chip_art.process import Process

REPO = Path(__file__).resolve().parents[1]
TT_ALLOWLIST = REPO / "tests/data/tinytapeout_sg13cmos5l_valid_layers.yaml"


def _pinned_root() -> Path:
    """IHP_PDK_ROOT, checked out at the workflow's pin."""
    root = os.environ.get("IHP_PDK_ROOT")
    if root is None:
        pytest.skip("set IHP_PDK_ROOT to the pinned IHP-Open-PDK checkout")
    root = Path(root)
    pin = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text())["env"]["IHP_PDK_COMMIT"]
    assert subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip() == pin
    return root


@pytest.fixture(params=["sg13g2", "sg13cmos5l"])
def stack(request):
    root = _pinned_root()
    name = request.param
    return Process.load(name), root / f"ihp-{name}"


def test_ihp_rules_and_layer_map(stack):
    proc, pdk = stack
    tech = pdk / "libs.tech/klayout/tech"
    drc = tech / "drc/rule_decks"
    rules = json.loads((drc / f"{proc.name}_tech_default.json").read_text())["drc_rules"]
    lef = (pdk / f"libs.ref/{proc.name}_stdcell/lef/{proc.name}_tech.lef").read_text()
    assert proc.dbu_um == 1 / int(re.search(r"DATABASE MICRONS (\d+)", lef)[1])
    assert proc.grid_um == float(re.search(r"MANUFACTURINGGRID ([.\d]+)", lef)[1]) == rules["grid"]
    pairs = dict((name, (int(layer), int(dtype))) for name, layer, dtype in re.findall(
        r"^(\w+) = get_polygons\((\d+), (\d+)\)", (drc / "layers_def.drc").read_text(), re.M))
    assert proc.pr_boundary == pairs["prboundary_drw"]
    assert proc.fill_exclusion == (pairs["nometfiller_drw"],)
    assert proc.max_unslotted_um == rules["Slt_c"]
    assert proc.wide_um == rules["M1_f_w"] == rules["Mn_f_w"]
    angles = (drc / "geometry/3_2_angle.drc").read_text()
    ortho45 = re.search(r"ORTHO_45_LAYERS = \{(.*?)\}", angles, re.S)[1]
    # KLayout's absolute 45-degree check includes the opposite diagonal.
    assert "without_angle(0, absolute).without_angle(45, absolute).without_angle(90, absolute)" in angles
    assert proc.legal_angles == (0, 45, 90, 135)
    for name, lay in proc.layers.items():
        assert lay.gds == pairs[f"{name.lower()}_drw"]
        assert f'"{name.lower()}_drw"' in ortho45
        assert f"LAYER {name}\n" in lef
        if name.startswith("Top"):
            key = name.replace("TopMetal", "TM")
            width = rules[f"{key}_a"]
            space = max(rules[f"{key}_b"], rules.get(f"{key}_bR", 0))
            expected = width, space, space, width ** 2
        else:
            key = "M1" if name == "Metal1" else "Mn"
            width = max(rules[f"{key}_a"], rules[f"{key}_g"])
            # Use the largest parallel-run spacing everywhere, including corners.
            space = max(rules[f"{key}_{suffix}"] for suffix in ("b", "e", "f", "i"))
            expected = width, space, space, rules[f"{key}_d"]
        assert (lay.min_width, lay.min_space, lay.wide_space, lay.min_area) == pytest.approx(expected)


def test_what_the_decks_check_on_nometfiller(stack, tmp_path, monkeypatch):
    """The specification's DRC coverage section: Seal.l reaches NoMetFiller by
    enumerating every layer, but only beside a seal ring. Without one, only
    SG13CMOS5L checks it, for its grid."""
    if shutil.which("klayout") is None:
        pytest.skip("the klayout binary runs the pinned decks")
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    import drc_coverage
    import pdk_drc

    proc, pdk = stack
    marker = proc.fill_exclusion[0]
    runset = pdk_drc.RUNSETS[proc.name]
    text = "\n".join(map(drc_coverage.code, drc_coverage.deck_sources(runset, pdk.parent)))
    grid_rule = proc.name == "sg13cmos5l"
    assert marker in drc_coverage.enumerated_layers(text)
    assert (marker in drc_coverage.used_layers(text)) == grid_rule

    def findings(deck_name, x, seal=False):
        layout = db.Layout()
        layout.dbu = proc.dbu_um
        cell = layout.create_cell("marker")
        cell.shapes(layout.layer(*marker)).insert(db.DBox(x, 1, x + 1, 2))
        if seal:
            cell.shapes(layout.layer(39, 4)).insert(db.DBox(0, 0, 20, 20))  # EdgeSeal.boundary
        gds = tmp_path / "marker.gds"
        layout.write(str(gds))
        deck, report, switches = next(run for run in pdk_drc.deck_runs(runset, pdk.parent, gds.with_suffix(".lyrdb"))
                                      if run[0].stem == deck_name)
        counts, listed = pdk_drc.run_deck(deck, gds, report, switches)
        return dict(counts), set(listed)

    main, maximal = runset.deck.stem, f"{proc.name}_maximal"
    for x, seal, expected in ((21, False, {}), (1, True, {}), (21, True, {"Seal.l": 1})):
        counts, listed = findings(main, x, seal)
        assert counts == expected
        assert ("Seal.l" in listed) == seal
    counts, listed = findings(maximal, 1.001)
    assert set(counts) == ({"OffGrid.NoMetFiller"} if grid_rule else set())
    assert ("OffGrid.NoMetFiller" in listed) == grid_rule


def test_density_rules_are_listed_only_on_a_finding(tmp_path, monkeypatch):
    """The specification's DRC coverage section: Metal2 is listed below its
    minimum global density and above its maximum, and a layout between them,
    which lists neither, is still accepted beside the others."""
    root = _pinned_root()
    if shutil.which("klayout") is None:
        pytest.skip("the klayout binary runs the pinned deck")
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    import drc_coverage
    import pdk_drc

    runset = pdk_drc.RUNSETS["sg13cmos5l"]
    proc = runset.geometry
    macros = []
    for width in (0.6, 1.0, 1.4):  # 28.8, 48.0 and 67.2 % of a 100 um square; the limits are 35 and 60 %
        layout = db.Layout()
        layout.dbu = proc.dbu_um
        cell = layout.create_cell(f"strips_{width}")
        for layer in (proc.pr_boundary, *proc.fill_exclusion):
            cell.shapes(layout.layer(*layer)).insert(db.DBox(0, 0, 100, 100))
        for x in range(1, 99, 2):
            cell.shapes(layout.layer(*proc.layer("Metal2").gds)).insert(db.DBox(x, 1, x + width, 99))
        macros.append(tmp_path / f"strips_{width}.gds")
        layout.write(str(macros[-1]))

    def density_run(runset, pdk_root, report):
        return [run for run in pdk_drc.deck_runs(runset, pdk_root, report) if run[0].stem == "density"]

    for gds in macros:
        (deck, report, switches), = density_run(runset, root, gds.with_suffix(".drc.lyrdb"))
        pdk_drc.run_deck(deck, gds, report, switches)
    monkeypatch.setattr(drc_coverage, "deck_runs", density_run)
    on_a_finding = drc_coverage.finding_only(drc_coverage.code(deck))
    assert {"M#{met_no}.j", "M#{met_no}.k", "M#{metalfiller_no}Fil.h"} <= on_a_finding
    found = drc_coverage.rules_by_deck(runset, macros, root, on_a_finding)["density.drc"]
    common = drc_coverage.in_every_report(found)
    assert [sorted(rules - set(common)) for rules in found.values()] == [["M2.j"], [], ["M2.k"]]


def test_ihp_optical_stack_and_step_macro(stack):
    proc, pdk = stack
    tech = pdk / "libs.tech/klayout/tech"
    d25 = (tech / f"d25/{proc.name}_beol.lyd25").read_text()
    metals = re.findall(r'z\(((?:Top)?Metal\d),[^\n]*zstart: ([\d.]+),\s*height: ([\d.]+)', d25)
    assert list(proc.layers) == [name for name, _, _ in reversed(metals)]
    for name, base, height in metals:
        layer = proc.layers[name]
        assert layer.thickness == float(height)
        assert layer.z_top == pytest.approx(float(base) + float(height))
        assert layer.material == "Al"
        assert layer.display_name == name.replace("TopMetal", "TM").replace("Metal", "M")
    assert proc.substrate == "Si"
    # The 5L cross section planarises through TM1. G2 grows TM2 on the last IMD.
    xs = (tech / f"xsect/{proc.name}_for_EM.xs").read_text()
    planar_top = "imd5 = deposit(t_tm1)" in xs
    assert proc.surface_z_um == pytest.approx(float(metals[0][1]) + (float(metals[0][2]) if planar_top else 0))
    report = json.loads((REPO / f"art/metal_steps/build/{proc.name}_steps.json").read_text())
    passivation = [1000 * float(v) for v in re.findall(r"^t_passi[12] = ([.\d]+)", xs, re.M)]
    assert list(proc.passivation_nm) == report["passivation_assumed_nm"] == passivation


def test_the_tiny_tapeout_allowlist_resolves_through_the_pinned_layer_properties():
    """Every name on the recorded allowlist is the (layer, datatype) the pinned
    PDK's layer properties give it, which is how the precheck resolves them."""
    root = _pinned_root()
    record = yaml.safe_load(TT_ALLOWLIST.read_text(encoding="utf-8"))
    through = record["resolved_through"]
    pin = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text())["env"]["IHP_PDK_COMMIT"]
    assert (through["repo"], through["commit"]) == ("IHP-GmbH/IHP-Open-PDK", pin)
    props = ET.parse(root / through["path"]).getroot().findall("properties")
    sources = {p.findtext("name"): p.findtext("source") for p in props}
    assert {name: [int(n) for n in sources[name].split("/")] for name in record["layers"]} == record["layers"]
    allowed = {tuple(pair) for pair in record["layers"].values()}
    proc = Process.load("sg13cmos5l")
    drawn = {lay.gds for name, lay in proc.layers.items() if name in ("Metal1", "Metal2", "Metal3", "Metal4")}
    assert drawn | {proc.pr_boundary} <= allowed
    assert proc.nofill_layers == {name: tuple(record["layers"][name]) for name in ("Metal2.nofill", "Metal3.nofill")}
    assert not allowed & {proc.layer("TopMetal1").gds, *proc.fill_exclusion}
