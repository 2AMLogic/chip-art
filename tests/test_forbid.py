"""A build may forbid layers. A forbidden metal gets no shapes in the GDS and
no obstruction in the LEF, a forbidden ``fill_exclusion`` leaves the marker
out, and a recipe or an ink that needs a forbidden layer fails naming it
instead of being dropped. The shipped specs are held to the same rules, and
the committed macro for Tiny Tapeout's CMOS5L allowlist to its own in
tests/test_committed_macros.py."""

import re
from pathlib import Path

import klayout.db as db
import numpy as np
import pytest
import yaml

from gf180_chip_art import optics
from gf180_chip_art.build import build, write_macro
from gf180_chip_art.compose import ArtSpec
from gf180_chip_art.legalize import legalize
from gf180_chip_art.patterns import Grating, Recipe, Solid
from gf180_chip_art.process import FILL_EXCLUSION, Process
from test_process import _write

REPO = Path(__file__).resolve().parent.parent
FORBID = ("LinB", FILL_EXCLUSION)


@pytest.fixture
def proc(tmp_path) -> Process:
    return Process.load(_write(tmp_path))


def _grid(with_linb: bool = True) -> np.ndarray:
    """LinA everywhere, with a grating in the middle, over LinB there when asked."""
    grid = np.empty((12, 12), dtype=object)
    grid[:, :] = Recipe.of({"LinA": Solid()})
    grid[4:8, 4:8] = Recipe.of({"LinA": Grating(0.6, 90), **({"LinB": Solid()} if with_linb else {})})
    return grid


def _drawn(gds: Path) -> set[tuple[int, int]]:
    ly = db.Layout()
    ly.read(str(gds))
    return {(ly.get_info(i).layer, ly.get_info(i).datatype) for i in ly.layer_indexes()
            if ly.top_cell().shapes(i).size()}


def _obstructed(lef: Path) -> list[str]:
    return re.findall(r"LAYER (\w+) ;", lef.read_text(encoding="utf-8"))


def test_a_forbidden_metal_is_neither_drawn_nor_obstructed_and_the_marker_is_gone(tmp_path, proc):
    out = tmp_path / "out"
    info = build(_grid(with_linb=False), "probe", 0.5, 1.0, [optics.View()], optics.Stack(proc), out, proc,
                 forbid=FORBID)
    assert _drawn(out / "probe.gds") == {proc.pr_boundary, proc.layer("LinA").gds}
    assert _obstructed(out / "probe.lef") == ["LinA"]
    assert info["forbidden_layers"] == sorted(FORBID)


def test_nothing_forbidden_keeps_every_marker_and_obstruction(tmp_path, proc):
    info = write_macro("probe", {"LinB": db.Region([db.Box(0, 0, 1000, 1000)])}, (2, 2), 0.5, 1.0, tmp_path, proc)
    assert _drawn(tmp_path / "probe.gds") == {proc.pr_boundary, *proc.fill_exclusion, proc.layer("LinB").gds}
    assert _obstructed(tmp_path / "probe.lef") == ["LinA", "LinB"]
    assert info["forbidden_layers"] == []


def test_a_recipe_that_needs_a_forbidden_layer_fails_naming_it(tmp_path, proc):
    with pytest.raises(ValueError, match="LinB: forbidden in this build, but a recipe needs it"):
        legalize(_grid(), 0.5, proc, FORBID)
    out = tmp_path / "never"
    with pytest.raises(ValueError, match="LinB: forbidden in this build, but a recipe needs it"):
        build(_grid(), "probe", 0.5, 1.0, [optics.View()], optics.Stack(proc), out, proc, forbid=FORBID)
    assert not out.exists()


def test_shapes_on_a_forbidden_layer_are_refused_not_dropped(tmp_path, proc):
    with pytest.raises(ValueError, match="LinB: forbidden in this build, but drawn"):
        write_macro("probe", {"LinB": db.Region([db.Box(0, 0, 1000, 1000)])}, (2, 2), 0.5, 1.0, tmp_path, proc,
                    forbid=FORBID)


@pytest.mark.parametrize("name, problem", [
    ("pr_boundary", "the PR boundary is the macro's outline and cannot be forbidden"),
    ("LinC", r"cannot forbid 'LinC': not one of its layers \(LinA, LinB\) or 'fill_exclusion'"),
])
def test_a_name_that_is_no_layer_nor_the_marker_is_refused(proc, name, problem):
    with pytest.raises(ValueError, match=problem):
        proc.forbidden([name])


def _spec(tmp_path, layers: dict, **over) -> list[ArtSpec]:
    path = tmp_path / "probe.yaml"
    path.write_text(yaml.safe_dump({
        "name": "probe", "image": "probe.png", "pixel_um": 1.0, "process": _write(tmp_path).name,
        "inks": [{"name": "a", "match": ["#3ad8ff"], "layers": layers}], **over}), encoding="utf-8")
    return ArtSpec.load_all(path)


def test_a_spec_forbids_layers_and_an_ink_that_needs_one_fails(tmp_path):
    both = {"LinA": "solid", "LinB": "solid"}
    assert _spec(tmp_path, both)[0].forbid == ()
    assert _spec(tmp_path, {"LinA": "solid"}, forbid=["fill_exclusion", "LinB"])[0].forbid == tuple(sorted(FORBID))
    with pytest.raises(ValueError, match="ink 'a' needs LinB, which this build forbids"):
        _spec(tmp_path, both, forbid=["LinB"])
    with pytest.raises(ValueError, match="'forbid' must be a list of layer names, not 'LinB'"):
        _spec(tmp_path, both, forbid="LinB")


def test_a_variant_may_forbid_what_another_variant_draws(tmp_path):
    path = tmp_path / "variants.yaml"
    path.write_text(yaml.safe_dump({
        "name": "probe", "image": "probe.png", "pixel_um": 1.0, "process": _write(tmp_path).name,
        "variants": {"all": {}, "a_only": {"forbid": ["LinB"]}},
        "inks": [{"name": "a", "match": ["#3ad8ff"], "layers": {"LinA": "solid"}}]}), encoding="utf-8")
    by_cell = {s.cell: s.forbid for s in ArtSpec.load_all(path)}
    assert by_cell == {"gf180_chip_art__probe_all": (), "gf180_chip_art__probe_a_only": ("LinB",)}


def test_a_spec_cannot_select_a_nofill_marker_its_process_lacks(tmp_path):
    with pytest.raises(ValueError, match=r"Metal2\.nofill"):
        _spec(tmp_path, {}, nofill=["Metal2.nofill"])


def test_a_spec_cannot_both_select_and_forbid_fill_exclusion(tmp_path):
    with pytest.raises(ValueError, match="fill_exclusion"):
        _spec(tmp_path, {}, process="sg13cmos5l", nofill=["Metal2.nofill"], forbid=["fill_exclusion"])


def test_selecting_one_nofill_replaces_the_default_marker(tmp_path):
    spec, = _spec(tmp_path, {}, process="sg13cmos5l", nofill=["Metal3.nofill"])
    write_macro("probe", {}, (2, 2), 0.5, 1.0, tmp_path, spec.process, nofill=spec.nofill)
    assert _drawn(tmp_path / "probe.gds") == {(189, 0), (30, 23)}


def test_only_the_cmos5l_owl_spec_forbids_layers():
    specs = [s for path in sorted(REPO.glob("art/*/*.yaml")) for s in ArtSpec.load_all(path)]
    cmos5l = [s for s in specs if s.process.name == "sg13cmos5l" and s.name == "owl"]
    assert len(cmos5l) == 1 and cmos5l[0].forbid == ("Metal1", "Metal4", "TopMetal1")
    assert all(s.forbid == () for s in specs if s.cell != cmos5l[0].cell)
