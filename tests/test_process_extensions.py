"""Copper, a film above the nitride, and rules a process does not have. Every
process here is made up."""

import dataclasses
import json

import klayout.db as db
import numpy as np
import pytest
import yaml

from gf180_chip_art import cli, optics, score
from gf180_chip_art.build import build
from gf180_chip_art.compose import ArtSpec
from gf180_chip_art.legalize import legalize, slot, violations, wide_edges
from gf180_chip_art.materials import MATERIALS
from gf180_chip_art.patterns import Grating, Halftone, Posts, Recipe, Solid
from gf180_chip_art.process import Film, Process
from gf180_chip_art.swatch import catalogue, swatch_cell, swatch_grid, swatch_pixel_um, swatch_size

BASE = """\
name: probe
dbu_um: 0.001
grid_um: 0.01
legal_angles: [0, 45, 90, 135]
max_unslotted_um: none
wide_um: none
pr_boundary: [100, 0]
fill_exclusion: [[101, 7]]
surface_z_um: 3.0
substrate: Si
layers:
  LinA: {gds: [1, 0], min_width: 0.3, min_space: 0.3, wide_space: none, wide_rule: none, min_area: none, z_top: 1.0, thickness: 0.3, material: Cu, display_name: A}
  LinB: {gds: [2, 0], min_width: 0.4, min_space: 0.5, wide_space: none, wide_rule: none, min_area: none, z_top: 2.0, thickness: 0.3, material: Al, display_name: B}
"""


def _raw(**top):
    return {**yaml.safe_load(BASE), **top}


def _proc(**top):
    return Process.from_dict(_raw(**top), "probe")


# -- copper ----------------------------------------------------------------------
def test_copper_is_red_and_aluminium_is_not():
    assert _proc().layer("LinA").material == "Cu"
    wl = np.array([450.0, 700.0])
    blue, red = optics.reflectance([], "Cu", wl)
    assert red - blue > 0.2
    blue, red = optics.reflectance([], "Al", wl)
    assert red - blue < 0.2
    n = MATERIALS["Cu"](optics.WL)
    assert (n.real > 0).all() and (n.imag < 0).all()  # n - ik


# -- the film above the nitride --------------------------------------------------
def test_top_film_reflectance_matches_an_independent_airy_sum():
    stack = optics.Stack(_proc(passivation_nm=[500, 600], top_film={"thickness_nm": 3000, "index": 1.7}), spread=0.0)
    wl = optics.WL
    # Fresnel recursion from the copper up, with the file's n - ik convention.
    index = [np.ones_like(wl), np.full_like(wl, 1.7), optics.n_si3n4(wl), optics.n_sio2(wl), MATERIALS["Cu"](wl)]
    thick = [3000.0, 600.0, 500.0 + 2000.0]  # film, nitride, oxide + 2 um down to LinA
    r = (index[3] - index[4]) / (index[3] + index[4])
    for j in (2, 1, 0):
        upper = (index[j] - index[j + 1]) / (index[j] + index[j + 1])
        phase = np.exp(-4j * np.pi * index[j + 1] * thick[j] / wl)
        r = (upper + r * phase) / (1 + upper * r * phase)
    np.testing.assert_allclose(stack.spectrum("LinA"), np.abs(r) ** 2, atol=1e-12)
    bare = optics.Stack(stack.process, top_film=None, spread=0.0)
    assert len(bare.surface_films("LinB")[0]) == 2
    for top in ("LinB", "LinA", None):
        assert np.abs(stack.spectrum(top) - bare.spectrum(top)).max() > 0.01


def test_no_film_and_a_zero_film_predict_as_before():
    proc = _proc()
    assert proc.top_film is None and optics.Stack(proc).top_film is None
    films, _ = optics.Stack(proc).surface_films("LinB")
    assert films == [(optics.n_si3n4, 600.0), (optics.n_sio2, 500.0)]
    zero = optics.Stack(proc, top_film=Film(0, 1.7))
    for top in ("LinB", "LinA", None):
        np.testing.assert_allclose(zero.spectrum(top), optics.Stack(proc).spectrum(top), atol=1e-12)


@pytest.mark.parametrize("film, field", [
    ({"thickness_nm": -1, "index": 1.7}, "thickness_nm"),
    ({"thickness_nm": float("inf"), "index": 1.7}, "thickness_nm"),
    ({"thickness_nm": float("nan"), "index": 1.7}, "thickness_nm"),
    ({"thickness_nm": "100", "index": 1.7}, "thickness_nm"),
    ({"thickness_nm": 100, "index": 0.9}, "index"),
    ({"thickness_nm": 100, "index": -1.7}, "index"),
    ({"thickness_nm": 100, "index": float("inf")}, "index"),
    ({"thickness_nm": 100, "index": True}, "index"),
    ({"thickness_nm": 100}, "index"),
    ({"index": 1.7}, "thickness_nm"),
    ({"thickness_nm": 100, "index": 1.7, "k": 0}, "'k'"),
    (None, "top_film"),
    ([100, 1.7], "top_film"),
])
def test_an_invalid_film_fails_the_load_naming_the_field(film, field):
    with pytest.raises(ValueError, match=field):
        _proc(top_film=film)


def _swatch_report(proc, tmp_path, **stack):
    pixel = swatch_pixel_um(proc)
    tile, gap = swatch_size(proc)
    grid, key = swatch_grid(proc, tile_px=tile, gap_px=gap)
    cell = swatch_cell(proc)
    build(grid, cell, pixel, 2.0, [optics.View()], optics.Stack(proc, **stack), tmp_path, proc, extra={"key": key})
    return tmp_path / f"{cell}.json"


@pytest.mark.parametrize("film", [None, {"thickness_nm": 2500.0, "index": 1.7}])
def test_the_scorer_rebuilds_the_stack_the_report_records(tmp_path, monkeypatch, film):
    raw = _raw(**({} if film is None else {"top_film": film}))
    proc = Process.from_dict(raw, "probe")
    path = _swatch_report(proc, tmp_path, passivation=(100.0, 50.0))
    report = json.loads(path.read_text())
    assert report.get("top_film_assumed") == film
    monkeypatch.setattr(score.Process, "load", lambda name: proc)
    stack = score.load_swatch(path).stack()
    assert stack.passivation == (100.0, 50.0) and stack.top_film == proc.top_film
    if film is None:
        # A report without the key had no film, even if the process now has one.
        later = dataclasses.replace(proc, top_film=Film(1000, 1.5))
        monkeypatch.setattr(score.Process, "load", lambda name: later)
        assert score.load_swatch(path).stack().top_film is None
    else:
        report["top_film_assumed"] = {"thickness_nm": -1, "index": 1.7}
        path.write_text(json.dumps(report))
        with pytest.raises(score.ScoreError, match="thickness_nm"):
            score.load_swatch(path)


def test_an_artwork_passivation_override_keeps_the_process_film(tmp_path):
    (tmp_path / "p.yaml").write_text(yaml.safe_dump(_raw(top_film={"thickness_nm": 10, "index": 1.5})))
    path = tmp_path / "art.yaml"
    path.write_text(yaml.safe_dump({"name": "a", "image": "a.png", "process": "p.yaml", "pixel_um": 1,
                                    "passivation": [100, 50], "inks": []}))
    spec = ArtSpec.load_all(path)[0]
    stack = optics.Stack(spec.process, passivation=spec.passivation)
    assert stack.passivation == (100, 50) and stack.top_film == Film(10, 1.5)


# -- rules that do not exist -----------------------------------------------------
def test_absent_rules_load_as_none():
    proc = _proc()
    lay = proc.layer("LinB")
    assert (proc.max_unslotted_um, proc.wide_um) == (None, None)
    assert (lay.wide_space, lay.wide_rule, lay.min_area) == (None, None, None)


@pytest.mark.parametrize("key", ["max_unslotted_um", "wide_um", "wide_space", "wide_rule", "min_area"])
@pytest.mark.parametrize("value", ["None", "NONE", "", "off", None, "missing"])
def test_only_the_word_none_says_a_rule_does_not_exist(key, value):
    raw = _raw()
    where = raw if key in raw else raw["layers"]["LinA"]
    if value == "missing":
        del where[key]
    else:
        where[key] = value
    with pytest.raises(ValueError, match=key):
        Process.from_dict(raw, "probe")


# name and display_name are free text, where "none" is a name like any other.
@pytest.mark.parametrize("key", ["dbu_um", "grid_um", "legal_angles", "pr_boundary", "fill_exclusion",
                                 "surface_z_um", "substrate", "gds", "min_width", "min_space", "z_top",
                                 "thickness", "material"])
def test_other_keys_do_not_accept_none(key):
    raw = _raw()
    where = raw if key in raw else raw["layers"]["LinA"]
    where[key] = "none"
    with pytest.raises(ValueError, match=key):
        Process.from_dict(raw, "probe")


@pytest.mark.parametrize("wide_um, layer, match", [
    (10.0, {"wide_space": 0.6}, "together"),
    (10.0, {"wide_rule": "square"}, "together"),
    ("none", {"wide_space": 0.6, "wide_rule": "square"}, "wide_um"),
])
def test_inconsistent_wide_rules_fail_the_load(wide_um, layer, match):
    raw = _raw(wide_um=wide_um)
    raw["layers"]["LinA"].update(layer)
    with pytest.raises(ValueError, match=match):
        Process.from_dict(raw, "probe")


def test_a_wide_um_no_layer_uses_does_nothing():
    lay = _proc(wide_um=1.0).layer("LinA")
    assert wide_edges(db.Region(db.Box(0, 0, 5000, 5000)), lay).is_empty()


def test_with_the_rules_absent_nothing_is_slotted_flagged_or_dropped():
    lay = _proc().layer("LinB")
    big = db.Region(db.Box(0, 0, 5_000_000, 5_000_000))
    assert slot(big, lay) == (big, 0)
    # Two huge plates at exactly the minimum space, and a minimum-width square.
    shapes = db.Region()
    for box in (db.Box(0, 0, 100_000, 100_000), db.Box(100_500, 0, 200_000, 100_000),
                db.Box(0, 200_000, 400, 200_400)):
        shapes.insert(box)
    assert violations(shapes, lay).is_empty()


def test_width_and_space_are_still_enforced():
    lay = _proc().layer("LinB")
    assert violations(db.Region(db.Box(0, 0, 390, 5000)), lay).count() == 1
    close = db.Region(db.Box(0, 0, 1000, 1000)) + db.Region(db.Box(1490, 0, 2490, 1000))
    assert violations(close, lay).count() == 2


def test_slots_and_gutter_fall_back_to_min_space():
    proc = _proc(max_unslotted_um=10.0)
    lay = proc.layer("LinB")
    assert lay.separation == lay.min_space
    region, cuts = slot(db.Region(db.Box(0, 0, 40_000, 40_000)), lay)
    assert cuts > 0 and violations(region, lay).is_empty()
    grid = np.full((10, 20), Recipe.of({"LinB": Solid()}), dtype=object)
    grid[:, 10:] = Recipe.of({"LinB": Grating(1.5, 0)})
    shapes, reports = legalize(grid, 0.5, proc)
    assert reports[0].removed == 0 and violations(shapes["LinB"], lay).is_empty()


def test_patterns_legaliser_and_swatch_run_without_the_rules(tmp_path):
    proc = _proc()
    for pat in (Halftone(0.1), Halftone(0.8), Grating(1.5, 0), Grating(1.5, 45), Posts(1.5)):
        grid = np.full((16, 16), Recipe.of({"LinA": pat}), dtype=object)
        shapes, reports = legalize(grid, 0.5, proc)
        assert reports[0].removed == 0 and not shapes["LinA"].is_empty()
    assert catalogue(proc)
    report = json.loads(_swatch_report(proc, tmp_path).read_text())
    assert all(e["polygons_removed_by_legaliser"] == 0 and e["slot_cuts"] == 0 for e in report["layers"])
    (tmp_path / "p.yaml").write_text(BASE)
    assert cli.main(["catalogue", "--process", str(tmp_path / "p.yaml")]) == 0
