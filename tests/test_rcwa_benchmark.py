"""The committed RCWA benchmark of the grating model (``optics/grating_rcwa.json``).

The data is produced offline by ``scripts/rcwa_benchmark.py``; these tests
only read it and the generator, so they run without the solver.
"""

import json
import math
from pathlib import Path

import numpy as np
import pytest

from gf180_chip_art import optics
from gf180_chip_art.patterns import Grating, Recipe
from gf180_chip_art.process import Process

DATA = json.loads((Path(__file__).resolve().parent.parent / "optics" / "grating_rcwa.json").read_text(encoding="utf-8"))
OBLIQUE = optics.View(mode="oblique", elevation=60, azimuth=0)
STACKS = {name: optics.Stack(Process.load(name)) for name in ("gf180mcuD", "sg13cmos5l")}
COMMITTED = {  # (process, ink): (pitch, line) on the grid, from the build JSONs
    ("gf180mcuD", "cyan"): (0.565, 0.280), ("gf180mcuD", "orange"): (0.675, 0.335), ("gf180mcuD", "eyes"): (0.700, 0.350),
    ("sg13cmos5l", "cyan"): (1.130, 0.450), ("sg13cmos5l", "orange"): (1.350, 0.540), ("sg13cmos5l", "eyes"): (1.395, 0.560),
}


def case(process, ink):
    return next(c for c in DATA["cases"] if c["process"] == process and c["ink"] == ink)


def in_band(case_):
    return [o for o in case_["orders"] if o["in_band"]]


# -- coverage ------------------------------------------------------------------
def test_every_committed_stroke_is_benchmarked_with_its_on_grid_geometry():
    assert len(DATA["cases"]) == 6
    for (process, ink), (pitch, line) in COMMITTED.items():
        c = case(process, ink)
        assert (c["pitch_um"], c["line_um"]) == pytest.approx((pitch, line))
        assert c["layer"] == ("Metal1" if process == "gf180mcuD" else "Metal2")
        # the same geometry the generator builds from the committed tuning pitch
        proc = Process.load(process)
        built = Grating(c["tuning_pitch_um"], 90, c["spec_duty"]).actual(proc.layer(c["layer"]))
        assert built == pytest.approx((pitch, line))
        stack = c["stack"]
        lay = proc.layer(c["layer"])
        films, _ = STACKS[process].surface_films(c["layer"])
        assert stack["oxide_over_grating_nm"] == pytest.approx(films[1][1])
        assert stack["metal_nm"] == pytest.approx(lay.thickness * 1000.0)
        assert stack["oxide_under_grating_nm"] == pytest.approx((lay.z_top - lay.thickness) * 1000.0)


def test_orders_one_to_three_and_the_band():
    for c in DATA["cases"]:
        assert [o["m"] for o in c["orders"]] == [1, 2, 3]
        for o in c["orders"]:
            lam = c["pitch_um"] * 1000.0 * math.sin(math.radians(60)) / o["m"]
            assert o["wavelength_nm"] == pytest.approx(lam)
            assert o["in_band"] == (380.0 <= lam <= 780.0)
            if o["in_band"]:
                assert set(o["rcwa"]) == {"s", "p", "unpolarised"}
                for pol in ("s", "p"):
                    r = o["rcwa"][pol]
                    assert 0.0 <= r["efficiency"] and r["absorbed"] >= -1e-9
                    assert r["reflected_total"] + r["transmitted_into_substrate"] + r["absorbed"] == pytest.approx(1.0)
            else:
                assert "rcwa" not in o and ("below" in o["omitted_because"] or "above" in o["omitted_because"])
        assert in_band(c), c["id"]


@pytest.mark.parametrize("process,expected", [("gf180mcuD", [1]), ("sg13cmos5l", [2, 3])])
def test_in_band_orders_per_stack(process, expected):
    got = sorted({o["m"] for c in DATA["cases"] if c["process"] == process for o in in_band(c)})
    assert got == expected
    # only the sg13cmos5l strokes send a third order into the band: 390 and 403 nm
    thirds = [o["wavelength_nm"] for o in in_band(case(process, "eyes")) + in_band(case(process, "orange")) if o["m"] == 3]
    if process == "sg13cmos5l":
        assert thirds == pytest.approx([402.7, 389.7], abs=0.5)


def test_duty_sweep_and_its_flags():
    for c in DATA["cases"]:
        assert [g["duty_nominal"] for g in c["sweep"]] == [0.3, 0.4, 0.5, 0.6]
        assert sum(g["is_committed_geometry"] for g in c["sweep"]) == (1 if c["process"] == "sg13cmos5l" or c["ink"] == "eyes" else 0)
        proc = Process.load(process := c["process"])
        lay = proc.layer(c["layer"])
        for g in c["sweep"]:
            w = max(proc.snap_up(lay.min_width), proc.snap(c["pitch_um"] * g["duty_nominal"]))
            assert g["line_um"] == pytest.approx(w * proc.dbu_um)
            violated = (c["pitch_um"] - g["line_um"] < proc.snap_up(lay.min_space) * proc.dbu_um)
            assert ("min_space" in (g["rule_violation"] or [])) == violated
            for o in in_band(g):
                assert {"s", "p"} <= set(o["rcwa"])
    # what the flags identify: a 30% line is too narrow for gf180mcuD and clamped
    cyan = case("gf180mcuD", "cyan")["sweep"]
    assert cyan[0]["width_clamped_to_min_width"] and cyan[0]["line_um"] == cyan[1]["line_um"] == 0.23
    assert cyan[3]["rule_violation"] == ["min_space"]
    # on sg13cmos5l half the pitch leaves under 0.6 um between lines
    assert all(g["rule_violation"] == ["min_space"] for g in case("sg13cmos5l", "cyan")["sweep"][2:])


# -- validation ----------------------------------------------------------------
def test_uniform_metal_control_meets_its_tolerance():
    ctrl = DATA["control"]
    assert ctrl["pass"] and ctrl["max_residual"] <= DATA["tolerances"]["control_reflectance_abs"]
    assert len(ctrl["runs"]) == 16  # both stacks, eight wavelengths each
    # the absorbing sign is identified, not assumed: the other sign is far off
    assert min(r["residual_wrong_sign"] for r in ctrl["runs"]) > 1e-3
    # the control is optics' own stack for the owl stroke, re-evaluated here
    r = ctrl["runs"][0]
    films, sub = STACKS[r["process"]].surface_films("Metal1" if r["process"] == "gf180mcuD" else "Metal2")
    lay = Process.load(r["process"]).layer("Metal1" if r["process"] == "gf180mcuD" else "Metal2")
    full = films + [(optics.MATERIALS["Al"], lay.thickness * 1000.0),
                    (optics.n_sio2, (lay.z_top - lay.thickness) * 1000.0)]
    assert r["tmm_reflectance"] == pytest.approx(float(optics.reflectance(full, "Si", np.array([r["wavelength_nm"]]))[0]))
    assert r["rcwa_s"] == pytest.approx(r["tmm_reflectance"], abs=DATA["tolerances"]["control_reflectance_abs"])


def test_convergence_meets_its_tolerance_and_energy_holds():
    tol = DATA["tolerances"]["order_efficiency_abs"]
    assert DATA["converged"] and DATA["energy_conservation_passive"]
    assert DATA["conventions"]["ladder"] == sorted(DATA["conventions"]["ladder"]) and len(DATA["conventions"]["ladder"]) >= 8
    for c in DATA["cases"]:
        for o in in_band(c):
            for pol in ("s", "p"):
                conv = o["convergence"][pol]
                assert len(conv["efficiencies"]) == len(DATA["conventions"]["ladder"])
                assert conv["final_change"] <= tol
                assert conv["final_change"] == pytest.approx(abs(conv["efficiencies"][-1] - conv["efficiencies"][-2]))
                assert conv["efficiencies"][-1] == pytest.approx(o["rcwa"][pol]["efficiency"])
                # the s refinement has settled to better than a percent of the p one
                if pol == "s":
                    assert conv["final_change"] <= tol / 100
    for e in DATA["energy_check"]["results"].values():
        assert abs(e["R_plus_T_minus_1"]) < 1e-9


def test_grcwa_cross_check_agrees_for_s():
    for c in DATA["cases"]:
        for o in in_band(c):
            x = o["cross_check_grcwa"]
            assert x["s"]["grcwa"] == pytest.approx(x["s"]["rcwa1d"], abs=1e-5)
            # grcwa's p history is kept as the evidence of its drift
            assert [h["N"] for h in o["grcwa_p_history"]] == [16, 32, 64]


# -- the comparison ------------------------------------------------------------
def test_simple_efficiency_is_the_oblique_models_peak():
    for c in DATA["cases"]:
        proc = Process.load(c["process"])
        view = OBLIQUE
        spectrum = optics._oblique(c["layer"], Grating(c["pitch_um"], 90, c["spec_duty"]), view, proc)
        for o in in_band(c):
            eff = (math.sin(math.pi * o["m"] * c["line_um"] / c["pitch_um"]) / (math.pi * o["m"])) ** 2
            metal = optics.MATERIALS["Al"](np.array([o["wavelength_nm"]]))[0]
            bare = float(abs((metal - 1) / (metal + 1)) ** 2)
            assert o["simple_efficiency"] == pytest.approx(eff * bare)
            # and that is the height of the Gaussian optics adds at this wavelength
            bw = max(4.0, c["pitch_um"] * 1000.0 * view.na / o["m"])
            near = int(np.argmin(np.abs(optics.WL - o["wavelength_nm"])))
            def lobe(k):
                lam_k = c["pitch_um"] * 1000.0 * math.sin(math.radians(60)) / k
                return ((math.sin(math.pi * k * c["line_um"] / c["pitch_um"]) / (math.pi * k)) ** 2
                        * math.exp(-0.5 * ((optics.WL[near] - lam_k) / max(4.0, c["pitch_um"] * 1000.0 * view.na / k)) ** 2))
            others = sum(lobe(k) for k in (1, 2, 3) if k != o["m"])
            bare_grid = float(abs((optics.MATERIALS["Al"](optics.WL)[near] - 1) / (optics.MATERIALS["Al"](optics.WL)[near] + 1)) ** 2)
            assert spectrum[near] == pytest.approx((eff + others) * bare_grid
                                                   * math.exp(-0.5 * ((optics.WL[near] - o["wavelength_nm"]) / bw) ** 2), rel=1e-6)
            assert o["efficiency_difference"]["unpolarised"] == pytest.approx(
                o["rcwa"]["unpolarised"]["efficiency"] - o["simple_efficiency"])
    # where the thin-grating formula is exactly zero (an even order at half duty)
    # the solver still sends light toward the camera
    zero = [o for c in DATA["cases"] if c["process"] == "sg13cmos5l" for g in c["sweep"] if g["duty_nominal"] == 0.5
            for o in in_band(g) if o["m"] == 2]
    assert len(zero) == 3 and sum(o["simple_efficiency"] < 1e-12 for o in zero) == 2  # eyes snap to 0.5018 duty
    assert all(o["rcwa"]["s"]["efficiency"] > 1e-3 or o["rcwa"]["p"]["efficiency"] > 1e-3 for o in zero)


def test_brightness_rankings_are_reproducible_and_ties_respected():
    ill = optics.illuminant(optics.WL) * optics.cmf(optics.WL)[:, 1]
    for process, report in DATA["brightness"].items():
        for key in ("simple", "s", "p", "unpolarised"):
            entry = report[key]
            for c in (x for x in DATA["cases"] if x["process"] == process):
                if key == "simple":
                    want = sum(np.interp(o["wavelength_nm"], optics.WL, ill) * o["simple_efficiency"] for o in in_band(c))
                else:
                    want = sum(np.interp(o["wavelength_nm"], optics.WL, ill) * o["rcwa"][key]["efficiency"] for o in in_band(c))
                assert entry["values"][c["ink"]] == pytest.approx(want, rel=1e-12)
            assert sorted(entry["ranking"], key=lambda k: -entry["values"][k]) == entry["ranking"]
            for a, b in entry["ties"]:
                assert abs(entry["values"][a] - entry["values"][b]) <= 2 * entry["tie_tolerance"]
        # the README's statement: unpolarised light keeps the simple ranking on both stacks
        assert report["unpolarised"]["ranking"] == report["simple"]["ranking"]


# -- the README's summary traces to the record -----------------------------------
def _readme_table():
    text = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    section = text[text.index("**How far off the thin-grating formula is.**"):]
    table = section[:section.index("**Does the brightness order change?**")]
    rows = [line for line in table.splitlines() if line.startswith("| ") and "nm" not in line
            and not line.startswith("| Stack") and not line.startswith("|---")]
    return [tuple(cell.strip() for cell in row.strip("|").split("|")) for row in rows]


def test_readme_efficiency_table_matches_the_record():
    rows = _readme_table()
    assert len(rows) == 6
    process = None
    for stack, ink, _orders, thin, s, p, unpolarised in rows:
        if stack:
            process = "gf180mcuD" if stack.startswith("gf180mcuD") else "sg13cmos5l"
        orders = in_band(case(process, ink))
        assert (thin, s, p, unpolarised) == (f"{sum(o['simple_efficiency'] for o in orders):.3f}",
                                            f"{sum(o['rcwa']['s']['efficiency'] for o in orders):.3f}",
                                            f"{sum(o['rcwa']['p']['efficiency'] for o in orders):.3f}",
                                            f"{sum(o['rcwa']['unpolarised']['efficiency'] for o in orders):.3f}")
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    # and the ranking table: every row is the record's own order of inks
    ranking = readme[readme.index("| Stack | Thin formula |"):readme.index("Under unpolarised light")]
    for line in ranking.splitlines()[2:]:
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells[0]:
            continue
        report = DATA["brightness"]["gf180mcuD" if cells[0] == "gf180mcuD" else "sg13cmos5l"]
        for cell, key in zip(cells[1:], ("simple", "unpolarised", "s", "p")):
            assert cell.split(", ") == report[key]["ranking"], (cells[0], key)


# -- the recorded conventions are the ones solved ------------------------------
def test_recorded_p_eigenproblem_is_the_one_the_solver_solves(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent / "scripts"))
    import rcwa1d

    assert "p eigenproblem [1/eps]^-1 (Kx [eps]^-1 Kx - I)" in DATA["conventions"]["grating_matrices"]
    eps_line, eps_gap, duty = -40.0 + 10.0j, 2.13, 0.5  # a metal line in oxide
    harmonics = np.arange(-8, 9)
    kx = math.sin(math.radians(60)) + harmonics * 0.9
    q = rcwa1d._layer_modes(("grating", eps_line, eps_gap, duty), kx, harmonics, "p")[2]
    eps = rcwa1d._toeplitz(rcwa1d.lamellar_series(eps_line, eps_gap, duty), harmonics)
    inv = rcwa1d._toeplitz(rcwa1d.lamellar_series(1 / eps_line, 1 / eps_gap, duty), harmonics)
    Kx = np.diag(kx)
    operator = np.linalg.solve(inv, Kx @ np.linalg.solve(eps, Kx) - np.eye(len(kx)))
    np.testing.assert_allclose(np.sort_complex(-q ** 2), np.sort_complex(np.linalg.eigvals(operator)), rtol=1e-8)
