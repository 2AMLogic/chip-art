"""The artwork spec reader (``compose.ArtSpec``) refuses a spec that still
uses the removed ``auto`` ink mode. An unknown key on an ink is otherwise
ignored, so without the refusal such an ink would silently draw nothing."""

from pathlib import Path

import pytest
import yaml

from gf180_chip_art import optics
from gf180_chip_art.compose import ArtSpec, compose
from gf180_chip_art.patterns import Halftone

AUTO_INK = {"name": "sky", "match": ["#3ad8ff"], "auto": {"view": {"mode": "brightfield"}}}


def load(tmp_path, ink: dict) -> list[ArtSpec]:
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump({"name": "probe", "image": "probe.png", "pixel_um": 1.0,
                                    "inks": [ink]}), encoding="utf-8")
    return ArtSpec.load_all(path)


def test_ink_with_layers_loads(tmp_path):
    ink = load(tmp_path, {"name": "outline", "match": ["#3ad8ff"],
                          "layers": {"Metal5": "solid"}})[0].inks[0]
    assert list(ink.fixed) == ["Metal5"]


@pytest.mark.parametrize("auto", [{}, None, AUTO_INK["auto"]])
def test_auto_ink_is_refused(tmp_path, auto):
    # Control: the same ink loads once the key is gone.
    assert len(load(tmp_path, {"name": "sky", "match": ["#3ad8ff"]})[0].inks) == 1
    with pytest.raises(ValueError, match="ink 'sky'.*auto"):
        load(tmp_path, {**AUTO_INK, "auto": auto})


def test_the_cmos5l_owl_glow_is_not_always_dimmer_than_its_stroke():
    """DR-0003's figures: from 60 degrees along +x the third-order glow is
    dimmer than the stroke of its colour at every level but 80 %."""
    spec, = ArtSpec.load_all(Path(__file__).resolve().parents[1] / "art/owl/sg13cmos5l.yaml")
    view = optics.View("oblique", elevation=60, azimuth=0, na=0.05)
    stack = optics.Stack(spec.process)
    grid, which = compose(spec)
    luminance = {ink.name: {} for ink in spec.inks}
    for recipe, k in {(r, k) for r, k in zip(grid.flat, which.flat) if r is not None}:
        (_, pattern), = recipe.items
        level = round(float(pattern.level), 1) if isinstance(pattern, Halftone) else None
        luminance[spec.inks[k].name][level] = optics.spectrum_to_xyz(optics.recipe_spectrum(recipe, view, stack))[1]
    for colour, stroke, glow in (("cyan", 0.000698, 0.001384), ("orange", 0.001793, 0.003551)):
        assert luminance[colour] == {None: pytest.approx(stroke, abs=5e-7)}
        levels = luminance[f"{colour}-glow"]
        assert levels[0.8] == pytest.approx(glow, abs=5e-7)
        assert {level for level, y in levels.items() if y > stroke} == {0.8}
        assert set(levels) == {0.2, 0.4, 0.6, 0.8, 1.0}
