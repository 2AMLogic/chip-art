"""The final geometry check asks the wide-metal spacing of the edges the deck
asks it of, so a thin arm or a notch on a polygon does not excuse the wide part
beside them (#79).

The fixtures are a block wider than ``wide_um`` every way with a neighbour
facing its intact top edge, one grid step below the layer's wide spacing and at
exactly that spacing: the block alone, with a thin arm on its right edge, with
a thin notch in its right edge, and a neighbour facing only the arm's tip. The
generator's verdict is checked on every shipped layer, and against the pinned
deck itself where CI's PDK checkouts and the ``klayout`` binary are available
(``PDK_ROOT``, ``IHP_PDK_ROOT``, ``SKY130_PDK_ROOT``); locally that half skips.
"""

import importlib.util
import math
import os
import shutil
from collections import Counter
from pathlib import Path

import pytest
from klayout import db

from gf180_chip_art.legalize import offgrid, violations, wide_edges
from gf180_chip_art.process import Process, shipped

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "pdk_drc.py"
EUCLID = db.Metrics.Euclidian
KINDS = ("plain", "arm", "notch", "armtip")

# The deck rule that holds the wide spacing on each layer: the wide rule where
# the deck has one, otherwise the ordinary spacing the floor makes decisive.
DECK_RULES = {
    "gf180mcuD": {"Metal1": "M1.2b", "Metal2": "M2.2b", "Metal3": "M3.2b", "Metal4": "M4.2b", "Metal5": "MT.2b"},
    "sky130A": {"met1": "m1.3ab", "met2": "m2.3ab", "met3": "m3.3cd", "met4": "m4.5ab", "met5": "m5.2"},
    "sg13g2": {f"Metal{n}": f"M{n}.f" for n in range(1, 6)},
    "sg13cmos5l": {f"Metal{n}": f"M{n}.f" for n in range(1, 5)},
}
# The deck's ordinary spacing rule on each layer: it is the rule above only
# where it is the wide rule too (sky130A met5), and must stay silent otherwise,
# so that the wide rule alone decides the fixture.
SPACE_RULES = {
    "gf180mcuD": {"Metal1": "M1.2a", "Metal2": "M2.2a", "Metal3": "M3.2a", "Metal4": "M4.2a", "Metal5": "MT.2a"},
    "sky130A": {"met1": "m1.2", "met2": "m2.2", "met3": "m3.2", "met4": "m4.2", "met5": "m5.2"},
    "sg13g2": {f"Metal{n}": f"M{n}.b" for n in range(1, 6)},
    "sg13cmos5l": {f"Metal{n}": f"M{n}.b" for n in range(1, 5)},
}


def _groups(process: str) -> list[tuple[str, bool, str, str]]:
    """(group, parallel run over 10 um?, kind, gap) for the deck runs, one
    group per fixture; a tip at the exact limit only repeats its verdict below
    it, so it is left out. The IHP M#.f rules need the parallel run and never
    see a tip, which the floor flags below the limit whatever the deck says;
    their short-run control is where the deck stays silent."""
    ihp = process.startswith("sg13")
    kinds = ("plain", "arm", "notch") if ihp else KINDS
    groups = [(f"{kind}_{gap}", ihp, kind, gap) for gap in ("below", "exact") for kind in kinds]
    groups = [g for g in groups if ihp or g[2] != "armtip" or g[3] == "below"]
    return groups + ([("short_run", False, "plain", "below")] if ihp else [])


def _um(value: float) -> int:
    return int(round(value * 1000))


def fixtures(lay, parallel: bool = False) -> dict[tuple[str, str], db.Region]:
    """``(kind, gap) -> shapes`` on one layer, in DBU. The block is wider than
    ``wide_um`` every way; the neighbour is a bar facing the intact top edge,
    overlapping it by more than 10 um with ``parallel``, and the thin arm or
    notch sits on the right edge, away from the checked edge. Everything but
    the gap clears the layer's width, spacing and area limits, so the wide rule
    decides."""
    proc = lay.process
    grid = proc.grid_dbu
    thin = max(_um(0.6), proc.snap_up(lay.min_width) + grid, proc.snap_up(lay.min_space) + grid)  # thin, but drawable
    thin_um = thin * proc.dbu_um
    wide = proc.snap_up(max(1.8 * proc.wide_um, 4 * thin_um))
    high = proc.snap_up(max(1.6 * proc.wide_um, 4 * thin_um))
    mid = high // 2 // grid * grid
    bar = max(_um(1.0), proc.snap_up(lay.min_width) + grid, proc.snap_up(math.sqrt(lay.min_area)) + grid)
    long = max(bar, _um(12.0) if parallel else _um(1.0))
    reach = proc.snap_up(min(3.0, proc.wide_um / 2))
    pad = proc.snap_up((long - thin) * proc.dbu_um / 2)
    block = db.Region(db.Box(0, 0, wide, high))
    arm = db.Region(db.Box(wide, mid, wide + reach, mid + thin))
    notch = db.Region(db.Box(wide - reach, mid, wide, mid + thin))
    out = {}
    for name, g in (("below", proc.snap_up(lay.wide_space) - grid), ("exact", proc.snap_up(lay.wide_space))):
        facing = db.Region(db.Box(0, high + g, long, high + g + bar))
        tip = db.Region(db.Box(wide + reach + g, mid - pad, wide + reach + g + bar, mid - pad + long))
        out[("plain", name)] = block + facing
        out[("arm", name)] = block + arm + facing
        out[("notch", name)] = block - notch + facing
        out[("armtip", name)] = block + arm + tip
    return {key: region.merged() for key, region in out.items()}


def expected(lay, kind: str, below: bool) -> bool:
    """Whether the deck's rule flags the fixture: nothing at the exact limit;
    a floor layer (wide spacing equal to its spacing) flags every gap below
    it; otherwise the plain block flags, and so do the arm and notch unless
    the rule drops a whole polygon for its short edges; the arm's tip never
    does."""
    if not below:
        return False
    if lay.wide_space == lay.min_space:
        return True
    if kind == "armtip":
        return False
    return kind == "plain" or lay.wide_rule != "polygon"


def _flagged(lay, shapes: db.Region) -> bool:
    return not violations(shapes, lay).is_empty()


@pytest.mark.parametrize("process", shipped())
def test_the_fixtures_are_legal_apart_from_the_gap_under_test(process):
    proc = Process.load(process)
    for name in proc.layers:
        lay = proc.layer(name)
        grid = proc.grid_dbu
        assert proc.snap_up(lay.wide_space) > grid
        for (kind, _), shapes in fixtures(lay, parallel=True).items():
            assert offgrid(shapes, proc) == 0, (name, kind)
            assert shapes.width_check(proc.snap_up(lay.min_width), False, EUCLID).is_empty(), (name, kind)
            assert shapes.with_area(None, math.ceil(lay.min_area / proc.dbu_um ** 2), False).is_empty(), (name, kind)
            if lay.wide_space > lay.min_space:
                assert proc.snap_up(lay.wide_space) - grid >= proc.snap_up(lay.min_space), name
                assert shapes.space_check(proc.snap_up(lay.wide_space) - grid, False, EUCLID).is_empty(), (name, kind)


@pytest.mark.parametrize("process", shipped())
def test_an_opening_keeps_the_wide_edges_of_a_polygon_with_short_edges(process):
    proc = Process.load(process)
    for name in proc.layers:
        lay = proc.layer(name)
        shapes = fixtures(lay)[("arm", "exact")]
        limit = math.floor(proc.wide_um / proc.dbu_um) + 1
        assert not shapes.edges().with_length(None, limit, False).is_empty()  # the whole-polygon rule drops this block
        wide = wide_edges(shapes, lay)
        assert wide.is_empty() == (lay.wide_rule == "polygon"), name


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("gap", ["below", "exact"])
@pytest.mark.parametrize("process", shipped())
def test_the_check_sees_the_wide_part_beside_an_arm_or_a_notch(process, kind, gap):
    proc = Process.load(process)
    for name in proc.layers:
        lay = proc.layer(name)
        assert _flagged(lay, fixtures(lay)[(kind, gap)]) == expected(lay, kind, gap == "below"), (name, kind, gap)


# -- the pinned decks ----------------------------------------------------------------
@pytest.fixture(scope="module")
def drc():
    spec = importlib.util.spec_from_file_location("pdk_drc", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def deck_counts(drc, tmp_path_factory) -> dict[str, dict[str, Counter]]:
    """One pinned-deck run per fixture group of each process whose checkout
    the environment names: ``process -> group -> findings per rule``. Every
    layer's fixture sits far apart on its own GDS layer, so a rule's findings
    are that layer's alone."""
    if shutil.which("klayout") is None:
        pytest.skip("the klayout binary runs the pinned decks")
    out = {}
    tmp = tmp_path_factory.mktemp("wide-decks")
    for process, rules in DECK_RULES.items():
        runset = drc.RUNSETS[process]
        root = os.environ.get(runset.pdk_env + "_ROOT")
        if root is None:
            continue
        proc = Process.load(process)
        counts = {}
        for group, parallel, kind, gap in _groups(process):
            gds = tmp / f"{process}_{group}.gds"
            layout = db.Layout()
            layout.dbu = proc.dbu_um
            cell = layout.create_cell("art")
            x = 0
            for name in rules:
                shapes = fixtures(proc.layer(name), parallel)[(kind, gap)]
                cell.shapes(layout.layer(*proc.layer(name).gds)).insert(shapes.transformed(db.Trans(x, 0)))
                x += shapes.bbox().width() + _um(50.0)
            layout.write(str(gds))
            deck, report, switches = drc.deck_runs(runset, Path(root), gds.with_suffix(".lyrdb"))[0]
            counts[group], _ = drc.run_deck(deck, gds, report, switches)
        out[process] = counts
    return out


def _skip_without_root(drc, process, deck_counts):
    if process not in deck_counts:
        pytest.skip(f"set {drc.RUNSETS[process].pdk_env}_ROOT to the pinned checkout")


@pytest.mark.parametrize("process", list(DECK_RULES))
def test_the_pinned_deck_and_the_check_agree_on_every_fixture(drc, process, deck_counts):
    _skip_without_root(drc, process, deck_counts)
    proc = Process.load(process)
    parallel = process.startswith("sg13")
    for group, _, kind, gap in _groups(process):
        counts = deck_counts[process][group]
        if group != "short_run":
            for name, rule in DECK_RULES[process].items():
                lay = proc.layer(name)
                deck = counts.get(rule, 0) > 0
                assert deck == _flagged(lay, fixtures(lay, parallel)[(kind, gap)]) == expected(lay, kind, gap == "below"), \
                    (name, group, rule, dict(counts))
                space = SPACE_RULES[process][name]
                assert (counts.get(space, 0) > 0) == (space == rule and deck), (name, group, dict(counts))


@pytest.mark.parametrize("process", ["sg13g2", "sg13cmos5l"])
def test_a_short_parallel_run_is_where_the_ihp_deck_stays_silent_and_the_floor_holds(drc, process, deck_counts):
    _skip_without_root(drc, process, deck_counts)
    proc = Process.load(process)
    counts = deck_counts[process]["short_run"]
    assert not [rule for rule in counts if rule.startswith("M")], dict(counts)
    for name in DECK_RULES[process]:
        assert _flagged(proc.layer(name), fixtures(proc.layer(name))[("plain", "below")]), name


@pytest.mark.parametrize("name", ["met1", "met2", "met3", "met4"])
def test_sky130_metal_is_wide_only_above_3_um(name):
    """DR-0004: a 3.000 um square erodes to nothing, the next grid step does not."""
    lay = Process.load("sky130A").layer(name)
    assert wide_edges(db.Region(db.Box(0, 0, 3000, 3000)), lay).is_empty()
    assert wide_edges(db.Region(db.Box(0, 0, 3005, 3005)), lay).count() == 4
