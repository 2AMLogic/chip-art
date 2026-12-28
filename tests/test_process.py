"""A process is data, passed through the pipeline: the shipped gf180mcuD
description loads by name or by path; a made-up process loads from a file
outside the package and builds a macro on its own layer numbers, grid and
angles; a description that lacks a value fails to load, naming it, and no
default takes its place; and no pipeline module keeps a gf180 fact of its
own."""

import ast
import importlib
import inspect
import json
import math
import re
from importlib.resources import files
from pathlib import Path

import klayout.db as db
import numpy as np
import pytest
import yaml
from PIL import Image

import gf180_chip_art
from gf180_chip_art import cli, optics
from gf180_chip_art.build import build
from gf180_chip_art.compose import ArtSpec
from gf180_chip_art.legalize import legalize, violations
from gf180_chip_art.patterns import Grating, Halftone, Posts, Recipe, Solid
from gf180_chip_art.process import LAYER_KEYS, PROCESS_KEYS, DESCRIPTIONS, Process, shipped
from gf180_chip_art.swatch import (LATTICE_UM, catalogue, corner_swatch_grid, first_pitch, longest_pitch, swatch_cell,
                                   swatch_grid, swatch_pixel_um, swatch_size, swatch_tile_um)

GF180 = Process.load("gf180mcuD")

# A made-up process: nothing in it is gf180mcuD's. Two metals with other
# names and layer numbers, a 10 nm grid, and only axis-parallel edges legal.
MADE_UP = """\
name: probe45
dbu_um: 0.001
grid_um: 0.01
legal_angles: [0, 90]
max_unslotted_um: 20.0
wide_um: 8.0
pr_boundary: [100, 0]
fill_exclusion: [[101, 7]]
surface_z_um: 3.0
substrate: Si
layers:
  LinA: {gds: [1, 10], min_width: 0.2, min_space: 0.2, wide_space: 0.3, wide_rule: isotropic, min_area: 0.1, z_top: 1.0, thickness: 0.3, material: Al, display_name: A}
  LinB: {gds: [2, 10], min_width: 0.3, min_space: 0.3, wide_space: 0.4, wide_rule: polygon, min_area: 0.2, z_top: 2.0, thickness: 0.3, material: Al, display_name: B}
"""


def _write(tmp_path: Path, text: str = MADE_UP, name: str = "probe45.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _edit(text: str, mutate) -> str:
    raw = yaml.safe_load(text)
    mutate(raw)
    return yaml.safe_dump(raw)


def _remove(key: str):
    def mutate(raw):
        del raw[key]
    return mutate


# -- loading by name or from a path ----------------------------------------------
def test_the_shipped_process_loads_by_name_and_by_its_path():
    assert shipped() == ["gf180mcuD", "sg13cmos5l", "sg13g2", "sky130A"]
    path = files("gf180_chip_art").joinpath(DESCRIPTIONS, "gf180mcuD.yaml")
    by_path = Process.load(path)
    assert by_path.name == "gf180mcuD"
    assert Process.load("gf180mcuD") == by_path == Process.load(str(path))
    assert by_path.top == "Metal5" and len(by_path.layers) == 5


def test_nominal_passivation_is_used_by_default_and_artwork_can_override_it(tmp_path):
    assert optics.Stack(GF180).passivation == (500, 600)
    proc = Process.load("sg13cmos5l")
    assert optics.Stack(proc).passivation == (1500, 400)
    spec = {"name": "steps", "image": "steps.pgm", "process": proc.name,
            "pixel_um": 5, "inks": []}
    path = tmp_path / "steps.yaml"
    path.write_text(yaml.safe_dump(spec))
    assert ArtSpec.load_all(path)[0].passivation == proc.passivation_nm
    path.write_text(yaml.safe_dump({**spec, "passivation": [100, 50]}))
    assert ArtSpec.load_all(path)[0].passivation == (100, 50)


def test_a_passivation_film_the_process_does_not_model_is_zero_and_nothing_less(tmp_path):
    assert Process.load("sky130A").passivation_nm == (600, 0)
    assert optics.Stack(Process.load("sky130A")).passivation == (600, 0)
    for films in ([600, -1], [-1, 0], [600], [600, 0, 1], [600, "0"], [float("inf"), 0], "600"):
        raw = yaml.safe_load(MADE_UP)
        raw["passivation_nm"] = films
        with pytest.raises(ValueError, match=r"'passivation_nm' must give \[oxide_nm, nitride_nm\]"):
            Process.load(_write(tmp_path, yaml.safe_dump(raw)))


def test_an_unknown_name_names_what_is_shipped():
    with pytest.raises(ValueError, match="unknown_proc.*gf180mcuD"):
        Process.load("unknown_proc")


def test_a_made_up_process_loads_from_a_path_outside_the_package(tmp_path):
    path = _write(tmp_path)
    assert not path.is_relative_to(Path(gf180_chip_art.__file__).parent)
    proc = Process.load(path)
    assert proc.name == "probe45"


def test_no_default_replaces_a_made_up_value(tmp_path):
    proc = Process.load(_write(tmp_path))
    assert (proc.dbu_um, proc.grid_um, proc.grid_dbu) == (0.001, 0.01, 10)
    assert proc.legal_angles == (0, 90)
    assert (proc.max_unslotted_um, proc.wide_um) == (20.0, 8.0)
    assert proc.pr_boundary == (100, 0) and proc.fill_exclusion == ((101, 7),)
    assert (proc.surface_z_um, proc.substrate) == (3.0, "Si")
    assert list(proc.layers) == ["LinA", "LinB"] and proc.top == "LinB"
    assert proc.top_down == ("LinB", "LinA")
    lina = proc.layer("LinA")
    assert lina.process is proc
    assert (lina.gds, lina.min_width, lina.min_space, lina.wide_space) == ((1, 10), 0.2, 0.2, 0.3)
    assert (lina.min_area, lina.z_top, lina.thickness, lina.material) == (0.1, 1.0, 0.3, "Al")
    assert (lina.wide_rule, proc.layer("LinB").wide_rule) == ("isotropic", "polygon")


def test_the_grid_follows_the_process(tmp_path):
    proc = Process.load(_write(tmp_path))
    assert (proc.snap(0.514), proc.snap_up(0.501), proc.snap_up(0.5)) == (510, 510, 500)
    assert (GF180.snap(0.514), GF180.snap_up(0.501), GF180.snap_up(0.5)) == (515, 505, 500)


@pytest.mark.parametrize("key", PROCESS_KEYS)
def test_a_description_missing_a_value_fails_naming_it(tmp_path, key):
    path = _write(tmp_path, _edit(MADE_UP, _remove(key)))
    with pytest.raises(ValueError, match=f"'{key}'"):
        Process.load(path)


@pytest.mark.parametrize("key", LAYER_KEYS)
def test_a_layer_missing_a_value_fails_naming_it(tmp_path, key):
    def mutate(raw):
        del raw["layers"]["LinB"][key]
    path = _write(tmp_path, _edit(MADE_UP, mutate))
    with pytest.raises(ValueError, match=f"LinB.*'{key}'"):
        Process.load(path)


def test_a_value_left_empty_is_a_missing_value(tmp_path):
    path = _write(tmp_path, MADE_UP.replace("wide_um: 8.0", "wide_um:"))
    with pytest.raises(ValueError, match="missing 'wide_um'"):
        Process.load(path)


def test_a_misspelled_key_is_refused(tmp_path):
    path = _write(tmp_path, MADE_UP.replace("wide_um: 8.0", "wideum: 8.0"))
    with pytest.raises(ValueError, match="missing 'wide_um'"):
        Process.load(path)


@pytest.mark.parametrize("rule", ["round", "Square", "polygon ", "", 1])
def test_an_unknown_wide_rule_is_refused(tmp_path, rule):
    raw = yaml.safe_load(MADE_UP)
    raw["layers"]["LinA"]["wide_rule"] = rule
    with pytest.raises(ValueError, match=r"LinA.*'wide_rule' must be one of square, isotropic, polygon"):
        Process.load(_write(tmp_path, yaml.safe_dump(raw)))


def test_an_unknown_key_is_refused(tmp_path):
    path = _write(tmp_path, MADE_UP.replace("substrate: Si", "substrate: Si\ncolour: blue"))
    with pytest.raises(ValueError, match="unknown 'colour'"):
        Process.load(path)


def test_a_grid_that_is_not_whole_database_units_is_refused(tmp_path):
    path = _write(tmp_path, MADE_UP.replace("grid_um: 0.01", "grid_um: 0.0125"))
    with pytest.raises(ValueError, match="grid_um"):
        Process.load(path)


def test_a_layer_above_the_planarised_surface_is_refused(tmp_path):
    path = _write(tmp_path, MADE_UP.replace("surface_z_um: 3.0", "surface_z_um: 0.5"))
    with pytest.raises(ValueError, match="LinA.*surface_z_um"):
        Process.load(path)


# -- the pipeline runs on a made-up process --------------------------------------
def _probe_grid() -> np.ndarray:
    grid = np.empty((12, 12), dtype=object)
    grid[:, :] = Recipe.of({"LinA": Solid()})
    grid[2:6, 2:6] = Recipe.of({"LinA": Grating(0.6, 90)})  # a 90 degree grating is legal here
    grid[8:12, 8:12] = Recipe.of({"LinA": Solid(), "LinB": Solid()})
    return grid


def test_a_macro_is_built_on_a_made_up_process_own_layers(tmp_path):
    proc = Process.load(_write(tmp_path))
    out = tmp_path / "out"
    info = build(_probe_grid(), "probe", 0.5, 1.0, [optics.View()], optics.Stack(proc), out, proc)
    ly = db.Layout()
    ly.read(str(out / "probe.gds"))
    drawn = {(ly.get_info(i).layer, ly.get_info(i).datatype) for i in ly.layer_indexes()}
    assert drawn == {(100, 0), (101, 7), (1, 10), (2, 10)}
    assert ly.dbu == 0.001 and info["size_um"] == [8.0, 8.0]
    assert [e["layer"] for e in info["layers"]] == ["LinA", "LinB"]
    assert all(e["polygons_removed_by_legaliser"] == 0 for e in info["layers"])
    lef = (out / "probe.lef").read_text(encoding="utf-8")
    assert re.findall(r"LAYER (\w+) ;", lef) == ["LinA", "LinB"]


def test_the_made_up_macro_is_on_its_own_grid_and_passes_its_own_rules(tmp_path):
    proc = Process.load(_write(tmp_path))
    shapes, reports = legalize(_probe_grid(), 0.5, proc)
    assert all(r.removed == 0 for r in reports)
    for name, region in shapes.items():
        assert violations(region, proc.layer(name)).is_empty()
        for poly in region.each():
            assert all(p.x % 10 == 0 and p.y % 10 == 0 for p in poly.each_point_hull())


def test_a_grating_at_an_angle_the_process_refuses_is_refused(tmp_path):
    proc = Process.load(_write(tmp_path))
    grid = np.empty((6, 6), dtype=object)
    grid[:, :] = Recipe.of({"LinA": Grating(0.6, 45)})
    with pytest.raises(ValueError, match="LinA: grating angle 45 is not a legal edge angle of probe45"):
        legalize(grid, 0.5, proc)
    grid[:, :] = Recipe.of({"LinA": Grating(0.6, 90)})
    _, reports = legalize(grid, 0.5, proc)
    assert reports[0].removed == 0


def test_an_angle_the_renderer_cannot_draw_is_refused_even_where_legal(tmp_path):
    proc = Process.load(_write(tmp_path, MADE_UP.replace("legal_angles: [0, 90]", "legal_angles: [0, 60, 90]")))
    grid = np.empty((6, 6), dtype=object)
    grid[:, :] = Recipe.of({"LinA": Grating(0.6, 60)})
    with pytest.raises(ValueError, match="LinA: the renderer draws a grating at 0, 45, 90, 135 degrees, not 60"):
        legalize(grid, 0.5, proc)


def test_the_process_decides_which_edges_are_legal(tmp_path):
    proc = Process.load(_write(tmp_path))
    diamond = db.Region(db.Polygon([db.Point(0, 0), db.Point(1000, 1000), db.Point(0, 2000), db.Point(-1000, 1000)])).merged()
    assert violations(diamond, proc.layer("LinA")).count() == 1  # every edge is diagonal
    assert violations(diamond, GF180.layer("Metal1")).is_empty()
    with pytest.raises(KeyError, match="probe45 has no layer 'Metal1'"):
        proc.layer("Metal1")


def test_the_optical_stack_follows_the_process(tmp_path):
    proc = Process.load(_write(tmp_path))
    stack = optics.Stack(proc, passivation=(100.0, 50.0))
    nit, ox = optics.n_si3n4, optics.n_sio2
    assert stack.surface_films("LinB") == ([(nit, 50.0), (ox, 100.0)], "Al")
    assert stack.surface_films(None) == ([(nit, 50.0), (ox, 3100.0)], "Si")
    assert stack.surface_films("LinA") == ([(nit, 50.0), (ox, 2100.0)], "Al")
    assert [name for name, _, _ in optics._visible_fractions(Recipe.of({"LinA": Solid(), "LinB": Solid()}), proc)] == ["LinB", "LinA", None]


def test_the_catalogue_is_built_on_the_process_layers(tmp_path, capsys):
    proc = Process.load(_write(tmp_path))
    names = {layer for _, rec in catalogue(proc) for layer in rec.layers()}
    assert names == {"LinA", "LinB"}
    assert len(catalogue(GF180)) == 118  # every recipe of the committed swatch
    assert len(catalogue(proc)) == 64  # its two legal angles, not the four
    assert cli.main(["catalogue", "--process", str(_write(tmp_path))]) == 0
    listed = capsys.readouterr().out
    assert "LinB: halftone" in listed and "Metal" not in listed and "45 deg" not in listed


OTHER_PROCESSES = ("sg13g2", "sg13cmos5l", "sky130A")


@pytest.mark.parametrize("name", ["gf180mcuD", *OTHER_PROCESSES])
def test_every_catalogue_pitch_is_one_its_layer_can_draw_and_the_swatch_can_show(name):
    proc = Process.load(name)
    pitches = [(layer, pat) for _, rec in catalogue(proc) for layer, pat in rec.items if isinstance(pat, (Grating, Posts))]
    assert pitches
    for layer, pat in pitches:
        lay = proc.layer(layer)
        assert math.isclose(pat.pitch_um / LATTICE_UM, round(pat.pitch_um / LATTICE_UM), abs_tol=1e-6), (layer, pat)
        assert first_pitch(lay, [0]) <= pat.pitch_um <= longest_pitch(), (layer, pat)
        if isinstance(pat, Grating):
            p, w = pat.actual(lay)
            assert w >= lay.min_width - 1e-9 and p - w >= lay.min_space - 1e-9, (layer, pat)
        elif (name, layer, pat.pitch_um) != FROZEN_BLANK_POST:
            _, cell, size = pat._ht(lay)._geometry(lay)
            assert (size * proc.dbu_um) ** 2 >= lay.min_area and cell - size >= proc.snap_up(lay.min_space), (layer, pat)


FROZEN_BLANK_POST = ("gf180mcuD", "Metal1", 0.6)  # the committed gf180mcuD swatch's blank tile, kept as is (#78)


@pytest.mark.parametrize("name, fine, top, recipes, top_gratings", [
    ("gf180mcuD", "Metal1", "Metal5", 118, 36),  # unchanged: the committed swatch
    ("sg13g2", "Metal1", "TopMetal2", 90, 0),  # no top-metal pitch is fine enough to show colour
    ("sg13cmos5l", "Metal1", "TopMetal1", 82, 0),
    ("sky130A", "met2", "met5", 82, 0),  # met1 ties met2 on line and gap; met2 draws the smaller dot
])
def test_the_catalogue_has_the_same_families_on_every_process(name, fine, top, recipes, top_gratings):
    proc = Process.load(name)
    cat = catalogue(proc)
    assert len(cat) == recipes
    assert [n for n, _ in cat[:len(proc.layers)]] == [f"solid {layer}" for layer in proc.layers]
    assert sum(" posts " in n for n, _ in cat) == 11
    assert sum(" over " in n and "grating" not in n for n, _ in cat) == 3 * len(proc.layers)
    assert sum(" over " in n and "grating" in n for n, _ in cat) == 3
    gratings = [n for n, _ in cat if re.fullmatch(r"\S+ grating \d\.\d\d um \d+ deg", n)]
    assert len([n for n in gratings if n.startswith(fine + " ")]) == 48
    assert len([n for n in gratings if n.startswith(top + " ")]) == top_gratings


def test_a_halftone_tile_is_named_for_the_coverage_it_draws():
    names = {n for n, _ in catalogue(Process.load("sg13g2"))}
    assert "TM2 41% over field" in names and "TM2 50% over field" not in names  # capped by the 5 um space
    assert "M5 50% over field" in {n for n, _ in catalogue(GF180)} and longest_pitch() == pytest.approx(2.702, abs=1e-3)


@pytest.mark.parametrize("name, cell, pixel, tile, size", [
    ("gf180mcuD", "gf180_chip_art__swatch", 0.8, 19.2, (24, 6)),
    ("sg13g2", "sg13g2_swatch", 5.0, 42.0, (9, 1)),  # TopMetal2's 5 um space sets the pixel, its 14 um screen the tile
    ("sg13cmos5l", "sg13cmos5l_swatch", 1.64, 19.68, (12, 3)),
    ("sky130A", "sky130A_swatch", 1.6, 19.2, (12, 3)),
])
def test_the_swatch_takes_its_cell_pixel_and_tile_from_the_process(name, cell, pixel, tile, size):
    proc = Process.load(name)
    assert swatch_cell(proc) == cell
    assert swatch_pixel_um(proc) == pixel and swatch_tile_um(proc) == tile
    assert swatch_size(proc) == size
    assert swatch_pixel_um(proc) >= max(max(l.min_width, l.min_space) for l in proc.layers.values())
    assert swatch_size(proc, tile_um=30.0, pixel_um=1.0) == (30, 5)  # given sizes are honoured; the gap stays 4.8 um


@pytest.mark.parametrize("name", OTHER_PROCESSES)
def test_the_command_line_builds_the_swatch_and_lists_the_catalogue_for_every_shipped_process(name, tmp_path, capsys):
    cat = catalogue(Process.load(name))
    assert cli.main(["catalogue", "--process", name]) == 0
    listed = capsys.readouterr().out.splitlines()
    assert len(listed) == len(cat) and all(n in line for (n, _), line in zip(cat, listed))
    assert cli.main(["swatch", "--process", name, "-o", str(tmp_path)]) == 0
    cell = f"{name}_swatch"
    ly = db.Layout()
    ly.read(str(tmp_path / f"{cell}.gds"))
    assert [c.name for c in ly.top_cells()] == [cell]
    report = json.loads((tmp_path / f"{cell}.json").read_text(encoding="utf-8"))
    assert report["process"] == name and [e["name"] for e in report["key"]] == [n for n, _ in cat]


def test_a_spec_names_its_process_and_the_command_line_overrides_it(tmp_path):
    art = tmp_path / "art"
    art.mkdir()
    _write(art)
    (art / "probe.yaml").write_text(yaml.safe_dump({
        "name": "probe", "image": "probe.png", "pixel_um": 1.0, "process": "probe45.yaml",
        "inks": [{"name": "a", "match": ["#3ad8ff"], "layers": {"LinA": "solid"}}]}), encoding="utf-8")
    spec = ArtSpec.load_all(art / "probe.yaml")[0]
    assert spec.process.name == "probe45" and list(spec.inks[0].fixed) == ["LinA"]
    # A spec for another process names a layer of that process; here it is refused.
    (art / "gf.yaml").write_text(yaml.safe_dump({
        "name": "gf", "image": "probe.png", "pixel_um": 1.0,
        "inks": [{"name": "a", "match": ["#3ad8ff"], "layers": {"LinA": "solid"}}]}), encoding="utf-8")
    with pytest.raises(KeyError, match="gf180mcuD has no layer 'LinA'"):
        ArtSpec.load_all(art / "gf.yaml")
    # Without its own process a spec is for the shipped one; --process overrides it.
    (art / "gf.yaml").write_text(yaml.safe_dump({
        "name": "gf", "image": "probe.png", "pixel_um": 1.0,
        "inks": [{"name": "a", "match": ["#3ad8ff"], "layers": {"Metal1": "solid"}}]}), encoding="utf-8")
    assert ArtSpec.load_all(art / "gf.yaml")[0].process == GF180
    with pytest.raises(KeyError, match="probe45 has no layer 'Metal1'"):
        ArtSpec.load_all(art / "gf.yaml", process=art / "probe45.yaml")


def test_process_names_and_paths_have_distinct_lookup_locations(tmp_path, monkeypatch, capsys):
    art = tmp_path / "art"
    art.mkdir()
    monkeypatch.chdir(tmp_path)
    _write(tmp_path, name="gf180mcuD")
    _write(art, name="gf180mcuD")
    _write(tmp_path, name="local.yaml")
    spec = {"name": "probe", "image": "probe.png", "pixel_um": 1.0, "inks": []}
    path = _write(art, yaml.safe_dump(spec), "art.yaml")
    assert ArtSpec.load_all(path)[0].process == GF180
    assert cli.main(["catalogue"]) == 0
    assert "Metal5" in capsys.readouterr().out

    _write(art, yaml.safe_dump({**spec, "process": "local.yaml"}), path.name)
    with pytest.raises(ValueError, match=re.escape(str(art / "local.yaml"))):
        ArtSpec.load_all(path)
    assert ArtSpec.load_all(path, process="local.yaml")[0].process.name == "probe45"

    _write(art, yaml.safe_dump({**spec, "process": "gf180mcuD"}), path.name)
    assert ArtSpec.load_all(path)[0].process == GF180
    _write(art, yaml.safe_dump({**spec, "process": "./gf180mcuD"}), path.name)
    assert ArtSpec.load_all(path)[0].process.name == "probe45"


@pytest.mark.parametrize(
    "key,pair",
    [
        ("LinA", [-1, 0]), ("LinB", [0, 65536]),
        ("pr_boundary", [65536, 0]), ("fill_exclusion", [[101, -1]]), ("fill_exclusion", [101, 7]),
        ("fill_exclusion", []), ("LinA", [2, 10]), ("LinA", [101, 7]), ("pr_boundary", [101, 7]),
    ],
)
def test_invalid_or_colliding_gds_mappings_fail_at_load(tmp_path, key, pair):
    raw = yaml.safe_load(MADE_UP)
    if key in raw["layers"]:
        raw["layers"][key]["gds"] = pair
    else:
        raw[key] = pair
    with pytest.raises(ValueError, match=key):
        Process.load(_write(tmp_path, yaml.safe_dump(raw)))


@pytest.mark.parametrize("field", ["material", "substrate"])
def test_unknown_optical_materials_fail_at_load(tmp_path, field):
    raw = yaml.safe_load(MADE_UP)
    record = raw["layers"]["LinA"] if field == "material" else raw
    record[field] = "Cu"
    with pytest.raises(ValueError, match=rf"{field}.*Cu"):
        Process.load(_write(tmp_path, yaml.safe_dump(raw)))


@pytest.mark.parametrize("same_layers", [False, True])
def test_build_rejects_a_different_optical_process_before_writing(tmp_path, same_layers):
    raw = yaml.safe_load(MADE_UP)
    proc = Process.from_dict(raw, "geometry process")
    if same_layers:
        raw["layers"] = dict(reversed(list(raw["layers"].items())))
        optical = Process.from_dict(raw, "optical process with metals in a different order")
    else:
        optical = GF180
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="optical stack.*process"):
        build(_probe_grid(), "probe", 0.5, 1.0, [optics.View()], optics.Stack(optical), out, proc)
    assert not out.exists()


@pytest.mark.parametrize("side,limit", [(100, 10.0), (100, 10.013), (20, 10.0)])
def test_slotting_bounds_the_largest_unslotted_square(tmp_path, side, limit):
    raw = yaml.safe_load(MADE_UP)
    raw["max_unslotted_um"] = limit
    proc = Process.load(_write(tmp_path, yaml.safe_dump(raw)))
    grid = np.full((side, side), Recipe.of({"LinA": Solid()}), dtype=object)
    shapes, reports = legalize(grid, 0.5, proc)
    assert reports[0].slots > 0 and reports[0].removed == 0
    largest = max(min(poly.bbox().width(), poly.bbox().height()) for poly in shapes["LinA"].each())
    assert largest * proc.dbu_um < limit


@pytest.mark.parametrize("angle", [0, 90])
@pytest.mark.parametrize("pitch", [1.58, 1.6])  # odd and even stripe widths in DBU
def test_orthogonal_gratings_do_not_cross_an_empty_band(tmp_path, angle, pitch):
    raw = yaml.safe_load(MADE_UP)
    raw.update(dbu_um=0.01, grid_um=0.01)
    raw["layers"]["LinA"].update(min_width=0.1, min_space=0.1, min_area=0.01)
    proc = Process.load(_write(tmp_path, yaml.safe_dump(raw)))
    grid = np.full((32, 32), Recipe.of({"LinA": Grating(pitch, angle)}), dtype=object)
    band = db.Box(0, 20, 320, 40)
    grid[28:30, :] = None
    if angle == 90:
        band = band.transformed(db.Trans.M45)
        grid = grid[::-1].T
    shapes, reports = legalize(grid, 0.1, proc)
    assert reports[0].removed == 0
    assert shapes["LinA"].area() > 0
    assert (shapes["LinA"] & db.Region(band)).is_empty()


@pytest.mark.parametrize("rule", ["isotropic", "square", "polygon"])  # an opening, an axis-aligned one, and the whole polygon
@pytest.mark.parametrize("wide_um,expected", [(1.016, 2), (1.02, 0)])
def test_wide_spacing_at_the_first_grid_size_above_the_limit(tmp_path, rule, wide_um, expected):
    raw = yaml.safe_load(MADE_UP)
    raw.update(grid_um=0.02, wide_um=wide_um)
    raw["layers"]["LinA"].update(min_space=0.1, wide_space=0.3, wide_rule=rule)
    proc = Process.load(_write(tmp_path, yaml.safe_dump(raw)))
    shapes = db.Region()
    shapes.insert(db.Box(0, 0, 1020, 1020))
    shapes.insert(db.Box(1220, 0, 1820, 1020))
    assert violations(shapes, proc.layer("LinA")).count() == expected


def test_legalize_checks_spacing_between_two_wide_shapes(tmp_path):
    raw = yaml.safe_load(MADE_UP)
    raw["wide_um"] = 2.0
    raw["layers"]["LinA"].update(min_width=0.1, min_space=0.1, wide_space=0.5)
    proc = Process.load(_write(tmp_path, yaml.safe_dump(raw)))
    recipe = Recipe.of({"LinA": Halftone(1.0)})
    grid = np.full((30, 61), recipe, dtype=object)
    grid[:, 30] = None
    shapes, reports = legalize(grid, 0.1, proc)
    assert reports[0].removed == 2
    assert shapes["LinA"].is_empty()


@pytest.mark.parametrize("dbu,grid,pixel,bevel,expected_size", [
    (0.0005, 0.0005, 0.5005, None, 0.5005),
    (0.001, 0.02, 0.5, {"corner": "se", "max_y_minus_x": 0.549, "step_um": 0.5}, 1.0),
])
def test_cli_writes_lef_and_report_from_the_stream_grid(tmp_path, dbu, grid, pixel, bevel, expected_size):
    raw = yaml.safe_load(MADE_UP)
    raw.update(dbu_um=dbu, grid_um=grid)
    _write(tmp_path, yaml.safe_dump(raw))
    Image.new("RGB", (1, 1), "#3ad8ff").save(tmp_path / "probe.png")
    spec = {"name": "probe", "cell": "probe", "image": "probe.png", "crop": "none",
            "process": "probe45.yaml", "pixel_um": pixel, "margin_um": 0,
            "inks": [{"name": "a", "match": ["#3ad8ff"], "layers": {"LinA": "solid"}}]}
    if bevel:
        spec.update(size_um=[1.0, 1.0], corner_bevel=bevel)
    path = _write(tmp_path, yaml.safe_dump(spec), "art.yaml")
    assert cli.main(["build", str(path)]) == 0
    out = tmp_path / "build"
    ly = db.Layout()
    ly.read(str(out / "probe.gds"))
    top = ly.top_cell()
    boundary = top.bbox(ly.layer(100, 0))
    assert boundary.width() * ly.dbu == pytest.approx(expected_size)
    lef = (out / "probe.lef").read_text(encoding="utf-8")
    size = re.search(r"SIZE (\S+) BY (\S+) ;", lef)
    assert [float(n) for n in size.groups()] == [expected_size, expected_size]
    info = json.loads((out / "probe.json").read_text(encoding="utf-8"))
    assert info["size_um"] == [expected_size, expected_size]
    rects = [[float(n) for n in coords.split()] for coords in re.findall(r"RECT (.*?) ;", lef)]
    fill = db.Region(top.shapes(ly.layer(101, 7)))
    obs = db.Region()
    for rect in rects:
        obs.insert(db.Box(*(round(n / ly.dbu) for n in rect)))
    assert (fill ^ obs).is_empty()
    if bevel:
        assert rects[0][3] == 0.54
        assert info["keepout_boxes_um"] == rects[:2]


@pytest.mark.parametrize("name,generated", [
    ("swatch", swatch_grid),
    ("corner_swatch", corner_swatch_grid),
])
def test_gf180_calibration_keys_match_the_committed_keys(name, generated):
    root = Path(__file__).resolve().parents[1]
    report = root / "art" / name / "build" / f"gf180_chip_art__{name}.json"
    assert generated(GF180)[1] == json.loads(report.read_text(encoding="utf-8"))["key"]


# -- no pipeline module keeps a process fact of its own ---------------------------
PIPELINE = ("build", "cli", "compose", "legalize", "materials", "optics", "patterns", "process", "swatch")
GF180_LAYERS = {(0, 0), (152, 5), (34, 0), (36, 0), (42, 0), (46, 0), (81, 0)}


def _constants(module: str):
    """The string constants, integer tuples and imported module names in a
    pipeline module's code, its docstrings left out."""
    tree = ast.parse(inspect.getsource(importlib.import_module(f"gf180_chip_art.{module}")))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    strings = [n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]
    tuples = [tuple(e.value for e in n.elts) for n in ast.walk(tree)
              if isinstance(n, ast.Tuple) and n.elts
              and all(isinstance(e, ast.Constant) and type(e.value) is int for e in n.elts)]
    imports = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    imports += [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    return strings, tuples, imports


@pytest.mark.parametrize("module", PIPELINE)
def test_no_pipeline_module_keeps_a_gf180_fact(module):
    strings, tuples, imports = _constants(module)
    assert not [s for s in strings if re.fullmatch(r"Metal\d|M\d", s)], strings
    assert not GF180_LAYERS.intersection(tuples), tuples
    assert not [m for m in imports if m and m.split(".")[-1] == "pdk"], imports
