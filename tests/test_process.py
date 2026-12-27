"""A process is data, passed through the pipeline: the shipped gf180mcuD
description loads by name or by path; a made-up process loads from a file
outside the package and builds a macro on its own layer numbers, grid and
angles; a description that lacks a value fails to load, naming it, and no
default takes its place; and no pipeline module keeps a gf180 fact of its
own."""

import ast
import importlib
import inspect
import re
from importlib.resources import files
from pathlib import Path

import klayout.db as db
import numpy as np
import pytest
import yaml

import gf180_chip_art
from gf180_chip_art import cli, optics
from gf180_chip_art.build import build
from gf180_chip_art.compose import ArtSpec
from gf180_chip_art.legalize import legalize, violations
from gf180_chip_art.patterns import Grating, Recipe, Solid
from gf180_chip_art.process import LAYER_KEYS, PROCESS_KEYS, DESCRIPTIONS, Process, shipped
from gf180_chip_art.swatch import catalogue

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
fill_exclusion: [101, 7]
surface_z_um: 3.0
substrate: Si
layers:
  LinA: {gds: [1, 10], min_width: 0.2, min_space: 0.2, wide_space: 0.3, min_area: 0.1, z_top: 1.0, thickness: 0.3, material: Al}
  LinB: {gds: [2, 10], min_width: 0.3, min_space: 0.3, wide_space: 0.4, min_area: 0.2, z_top: 2.0, thickness: 0.3, material: Al}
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
    assert shipped() == ["gf180mcuD"]
    path = files("gf180_chip_art").joinpath(DESCRIPTIONS, "gf180mcuD.yaml")
    by_path = Process.load(path)
    assert by_path.name == "gf180mcuD"
    assert Process.load("gf180mcuD") == by_path == Process.load(str(path))
    assert by_path.top == "Metal5" and len(by_path.layers) == 5


def test_an_unknown_name_names_what_is_shipped():
    with pytest.raises(ValueError, match="sg13g2.*gf180mcuD"):
        Process.load("sg13g2")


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
    assert proc.pr_boundary == (100, 0) and proc.fill_exclusion == (101, 7)
    assert (proc.surface_z_um, proc.substrate) == (3.0, "Si")
    assert list(proc.layers) == ["LinA", "LinB"] and proc.top == "LinB"
    assert proc.top_down == ("LinB", "LinA")
    lina = proc.layer("LinA")
    assert lina.process is proc
    assert (lina.gds, lina.min_width, lina.min_space, lina.wide_space) == ((1, 10), 0.2, 0.2, 0.3)
    assert (lina.min_area, lina.z_top, lina.thickness, lina.material) == (0.1, 1.0, 0.3, "Al")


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


# -- no pipeline module keeps a process fact of its own ---------------------------
PIPELINE = ("build", "cli", "compose", "legalize", "optics", "patterns", "process", "swatch")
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
