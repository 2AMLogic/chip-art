"""Re-read the rule values in the gf180mcuD process description
(src/gf180_chip_art/processes/gf180mcuD.yaml) from an installed PDK, when
there is one (PDK_ROOT/gf180mcuD or ~/.ciel/gf180mcuD). CI installs it;
locally the test skips without one."""

import os
import re
from pathlib import Path

import pytest
from klayout import db

from gf180_chip_art.process import Process

GF180 = Process.load("gf180mcuD")


def _deck():
    for root in [os.environ.get("PDK_ROOT"), str(Path.home() / ".ciel")]:
        if root:
            d = Path(root) / "gf180mcuD/libs.tech/klayout/tech/drc"
            if d.is_dir():
                return d
    pytest.skip("no gf180mcuD PDK installed")


def test_lower_metal_rules():
    text = (_deck() / "rule_decks/metal.rb").read_text()
    for i in range(1, 6):
        m = re.search(rf"{i} => {{ metal_drawn: 'metal{i}_drawn', min_width: ([\d.]+), min_space: ([\d.]+) }}", text)
        assert m, i
        if i < 5:  # Metal5 is the top metal in a 5LM stack: MT rules apply
            lay = GF180.layer(f"Metal{i}")
            assert (lay.min_width, lay.min_space) == (float(m[1]), float(m[2]))
    assert "0.1444" in text


def test_top_metal_11k_rules():
    text = (_deck() / "rule_decks/metaltop.rb").read_text()
    sec = text[text.index("9k/11k"):]
    m5 = GF180.layer("Metal5")
    assert f"width({m5.min_width}.um" in sec
    assert f"space({m5.min_space}.um" in sec
    assert f"{m5.wide_space}.um" in sec
    assert f"{m5.min_area}.um" in sec


def test_d_variant_is_5lm_11k():
    text = (_deck() / "options.rb").read_text()
    assert re.search(r"'gf180mcuD' => \{ metal_top: '11K', mim_option: 'B', metal_level: '5LM' \}", text)


def test_corner_cell_leaves_room_for_the_140_um_owl():
    """DR-0001 D4: the corner cell draws nothing but its outline in a square
    at its origin, which the 140 um owl fits with its metal well clear."""
    gds = _deck().parents[3] / "libs.ref/gf180mcu_fd_io/gds/gf180mcu_fd_io.gds"
    layout = db.Layout()
    layout.read(str(gds))
    corner = layout.cell("gf180mcu_fd_io__cor")
    assert corner.bbox().p1 == db.Point(0, 0) and layout.dbu == 0.001

    def drawn_within(pair, side):
        shapes = db.Region(corner.begin_shapes_rec(layout.find_layer(*pair)))
        return not (shapes & db.Region(db.Box(0, 0, side, side))).is_empty()

    pairs = {(info.layer, info.datatype) for index, info in zip(layout.layer_indexes(), layout.layer_infos())
             if not corner.begin_shapes_rec(index).at_end()} - {GF180.pr_boundary}
    metals = {layer.gds for layer in GF180.layers.values()}
    assert metals < pairs
    assert not [pair for pair in pairs if drawn_within(pair, 144_730)]
    assert not [pair for pair in metals if drawn_within(pair, 144_885)]
    assert [pair for pair in metals if drawn_within(pair, 144_900)] == [GF180.layer("Metal1").gds]
