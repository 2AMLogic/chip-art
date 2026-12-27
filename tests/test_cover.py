"""A preview may assume covering metal over the art: fill or power straps the
integrating die draws. The cover is resolved over the recipe grid, so a strap
wider than a pixel hides the art where it falls and a screen finer than one
reads as its coverage. Every preview is a prediction and the JSON says so;
the macro itself does not change with the cover."""

import json
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from gf180_chip_art import optics
from gf180_chip_art.build import build, covering, preview
from gf180_chip_art.compose import ArtSpec
from gf180_chip_art.patterns import Grating, Halftone, Recipe, Solid
from gf180_chip_art.process import Process
from test_process import _write

VIEWS = [optics.View(), optics.View(mode="oblique", elevation=60, azimuth=0)]


@pytest.fixture
def proc(tmp_path) -> Process:
    return Process.load(_write(tmp_path))


def _grid() -> np.ndarray:
    grid = np.empty((40, 40), dtype=object)
    grid[:, :] = Recipe.of({"LinA": Solid()})
    grid[10:30, 10:30] = Recipe.of({"LinA": Grating(0.6, 90)})
    return grid


def test_a_strap_wider_than_a_pixel_covers_whole_pixel_columns(tmp_path, proc):
    strap = Grating(10.0, 90, 0.1)  # 1.0 um lines every 10 um, running along y
    assert strap.describe(proc.layer("LinB")) == "grating 10.000 um pitch, 1.000 um lines, 90 deg"
    frac = covering((40, 40), 0.5, proc, {"LinB": strap})["LinB"]
    # Lines at x = 0 and 10 um: two whole 0.5 um pixel columns each, in every row, nothing between.
    assert [(c, frac[0, c]) for c in range(40) if frac[0, c]] == [(0, 1.0), (1, 1.0), (20, 1.0), (21, 1.0)]
    assert np.array_equal(frac, np.broadcast_to(frac[0], frac.shape))


def test_a_screen_near_the_pixel_size_reads_as_partial_coverage_averaging_its_own(tmp_path, proc):
    dots = Halftone(0.25, 1.0)  # 0.5 um dots on 1.0 um cells
    assert dots.coverage(proc.layer("LinB")) == 0.25
    frac = covering((40, 40), 0.5, proc, {"LinB": dots})["LinB"]
    assert 0 < frac.min() and frac.max() < 1  # no pixel is wholly covered
    assert frac.mean() == pytest.approx(0.25, abs=1e-9)


def test_the_covered_preview_differs_and_the_macro_does_not(tmp_path, proc):
    cover = {"LinB": Grating(10.0, 90, 0.1)}
    bare, clad = tmp_path / "bare", tmp_path / "clad"
    a = build(_grid(), "probe", 0.5, 1.0, VIEWS, optics.Stack(proc), bare, proc)
    b = build(_grid(), "probe", 0.5, 1.0, VIEWS, optics.Stack(proc), clad, proc, cover=cover)
    for ext in ("gds", "lef", "v", "lib"):
        assert (bare / f"probe.{ext}").read_bytes() == (clad / f"probe.{ext}").read_bytes(), ext
    assert [p["file"] for p in a["previews"]] == ["probe.preview-0.png", "probe.preview-1.png"]
    assert all(p["covering_metal"] == [] and p["prediction"] is True for p in a["previews"])
    assert [p["file"] for p in b["previews"]] == [
        "probe.preview-0.png", "probe.preview-0.covered.png", "probe.preview-1.png", "probe.preview-1.covered.png"]
    scale = 600 // 40
    for i, (bare_entry, clad_entry) in enumerate(zip(a["previews"], b["previews"][1::2])):
        assert clad_entry["covering_metal"] == ["LinB: grating 10.000 um pitch, 1.000 um lines, 90 deg"]
        assert clad_entry["prediction"] is True and clad_entry["view"] == bare_entry["view"]
        uncovered = np.asarray(Image.open(bare / bare_entry["file"])).astype(int)
        same = np.asarray(Image.open(clad / bare_entry["file"])).astype(int)
        covered = np.asarray(Image.open(clad / clad_entry["file"])).astype(int)
        assert np.array_equal(uncovered, same)  # the uncovered preview is the same picture
        changed = (uncovered != covered).any(-1)
        if i == 0:  # bright field: flat LinB is paler than the art under it, in all four columns
            assert changed.mean() == pytest.approx(0.1, abs=0.01) and changed.all(axis=0).sum() == 4 * scale
            assert covered[changed].mean() > uncovered[changed].mean()
        else:  # oblique: flat metal is dark, so the strap only shows where it crosses the lit grating
            assert changed.mean() == pytest.approx(0.025, abs=0.005)
            assert covered[changed].max(-1).max() == 0 and uncovered[changed].max(-1).min() > 0
    assert json.loads((clad / "probe.json").read_text())["previews"] == b["previews"]


def test_an_invalid_cover_fails_before_anything_is_written(tmp_path, proc):
    out = tmp_path / "never"
    with pytest.raises(ValueError, match="LinB: grating angle 60 is not a legal edge angle of probe45"):
        build(_grid(), "probe", 0.5, 1.0, VIEWS, optics.Stack(proc), out, proc,
              cover={"LinB": Grating(1.0, 60)})
    with pytest.raises(KeyError, match="probe45 has no layer 'LinC'"):
        build(_grid(), "probe", 0.5, 1.0, VIEWS, optics.Stack(proc), out, proc, cover={"LinC": Solid()})
    assert not out.exists()


def test_a_spec_names_its_cover_and_a_cover_that_follows_the_pixel_is_refused(tmp_path):
    def spec(cover):
        path = tmp_path / "probe.yaml"
        path.write_text(yaml.safe_dump({
            "name": "probe", "image": "probe.png", "pixel_um": 1.0, "process": _write(tmp_path).name,
            "cover": cover, "inks": [{"name": "a", "match": ["#3ad8ff"], "layers": {"LinA": "solid"}}]}),
            encoding="utf-8")
        return ArtSpec.load_all(path)[0]

    loaded = spec({"LinB": {"grating": {"pitch": 10, "angle": 90, "duty": 0.1}}, "LinA": {"halftone": 0.3}})
    assert loaded.cover == {"LinA": Halftone(0.3), "LinB": Grating(10.0, 90, 0.1)}
    assert spec(None).cover == {}
    with pytest.raises(ValueError, match="covering metal on LinB does not follow the pixel"):
        spec({"LinB": {"halftone": "luma"}})


def test_only_the_cmos5l_owl_spec_covers():
    specs = [s for path in sorted(Path(__file__).resolve().parent.parent.glob("art/*/*.yaml"))
             for s in ArtSpec.load_all(path)]
    with_cover = [s for s in specs if s.cover]
    assert [(s.cell, s.cover) for s in with_cover] == [
        ("sg13cmos5l_owl", {"Metal4": Grating(50.0, 90, 0.042)})]
