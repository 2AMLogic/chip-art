"""The calibration swatch: one tile per catalogue recipe.

The optics model's guesses (above all the unpublished passivation stack)
are replaced by photographing this cell on a real die under each view.
Tile *i* in the generated ``<cell>.json`` key is catalogue entry *i*, so a
photo can be read back into measured colours per recipe.

The catalogue is built for a process: its top metal, its finest metal (the
one that draws the smallest dot with its minimum gap around it) and the
metal in the middle of the stack are the three the recipes are drawn on.
Every pitch is on a fixed 0.1 um lattice that starts where the layer's own
rules let the pattern draw, so no recipe asks a layer for a line, a gap or
a dot it cannot make.

The cell, its pixel and its tile are the process's too. The gf180mcuD
swatch keeps the cell name and the geometry dies already integrate; a
process whose rules are coarser gets a larger pixel (the legaliser refuses
one smaller than a layer's minimum width or space) and a tile that still
holds a few periods of its coarsest recipe.
"""

from __future__ import annotations

import math

import numpy as np

from . import optics
from .patterns import DRAWABLE_ANGLES, Grating, Halftone, Posts, Recipe, Solid
from .process import DEFAULT_PROCESS, Process

LATTICE_UM = 0.1  # every pitch of the catalogue is a multiple of this
FINE_PITCHES = 12  # the finest metal's grating pitches, up the lattice from its first
TOP_PITCHES = 9  # the top metal's
POST_PITCHES = 11  # the post lattice pitches, from one step above the finest metal's first
MIXED_PITCHES = (2, 5, 8)  # which of the finest metal's grating pitches the mixed recipes repeat
HALFTONE_LEVELS = (0.25, 0.5, 0.75)
GAP_UM = 4.8  # between tiles
COLS = 12
PIXEL_UM = 0.8  # the gf180mcuD swatch's pixel: the finest any swatch is drawn at
TILE_UM = 19.2  # its tile; a coarser process gets one that holds TILE_PERIODS of its coarsest recipe
TILE_PERIODS = 3.0
VIEWS = (optics.View(), optics.View(mode="oblique", elevation=60, azimuth=0),
         optics.View(mode="oblique", elevation=60, azimuth=45))


def swatch_views() -> list[optics.View]:
    """The views the swatch is photographed under, one preview each."""
    return list(VIEWS)


def swatch_cell(proc: Process) -> str:
    """The swatch's cell: the name dies already use on the package's own
    process, ``<process>_swatch`` elsewhere (as ``sg13g2_steps`` is)."""
    if proc.name == DEFAULT_PROCESS:
        return "gf180_chip_art__swatch"
    return f"{proc.name}_swatch"


def _dot_um(lay) -> float:
    """The side of the smallest dot ``lay`` draws: its minimum width, or the
    side of its minimum area when that is larger."""
    return max(lay.min_width, math.sqrt(lay.min_area_um2))


def _grating_draws(pitch: float, angle: int, lay) -> bool:
    """Whether a half-duty grating finds legal geometry on ``lay``."""
    try:
        Grating(pitch, angle).actual(lay)
    except ValueError:
        return False
    return True


def first_pitch(lay, angles) -> float:
    """The smallest pitch on the lattice a half-duty grating draws on ``lay``
    at every one of ``angles``: a line and a gap of the layer's larger
    minimum, rounded up to the lattice, then up it until each angle fits
    (a diagonal needs a little more room than its pitch suggests)."""
    k = math.ceil(2 * max(lay.min_width, lay.min_space) / LATTICE_UM - 1e-9)
    while True:
        p = round(k * LATTICE_UM, 3)
        if all(_grating_draws(p, angle, lay) for angle in angles):
            return p
        k += 1


def _pitches(first: float, count: int) -> list[float]:
    return [round(first + i * LATTICE_UM, 3) for i in range(count)]


def longest_pitch(views=VIEWS) -> float:
    """The longest grating pitch the swatch still shows in colour: the
    highest order the optics model traces lands in the visible band when the
    oblique light arrives square to the lines. A coarser pitch is a striped
    mirror in every view."""
    orders = max(optics.ORDERS)
    s = max(math.sin(math.radians(v.elevation)) for v in views if v.mode == "oblique")
    return orders * optics.WL[-1] / 1000.0 / s


def catalogue(proc: Process) -> list[tuple[str, Recipe]]:
    """Every recipe the swatch measures, on the layers of ``proc``."""
    bottom_up = list(proc.layers)
    top = proc.top
    fine = min(bottom_up, key=lambda name: (_dot_um(proc.layer(name)) + proc.layer(name).min_space,
                                            bottom_up.index(name)))
    mid = bottom_up[len(bottom_up) // 2]
    angles = [angle for angle in DRAWABLE_ANGLES if angle in proc.legal_angles]
    fine_lay, top_lay = proc.layer(fine), proc.layer(top)
    fine_pitches = _pitches(first_pitch(fine_lay, angles), FINE_PITCHES)
    top_pitches = _pitches(first_pitch(top_lay, angles), TOP_PITCHES)
    visible = longest_pitch()
    out: list[tuple[str, Recipe]] = []
    # 1. Interference tones: each metal as the topmost reflector.
    for name in bottom_up:
        out.append((f"solid {name}", Recipe.of({name: Solid()})))
    # 2. Halftone top metal over each lower tone and over the bare field:
    #    the top metal's brightness mixed with the colour underneath. A tile
    #    is named by the coverage it draws, which the layer's rules can cap
    #    below the level asked for.
    top_display = top_lay.display_name
    for under in [None, *(name for name in bottom_up if name != top)]:
        for lvl in HALFTONE_LEVELS:
            m = {top: Halftone(lvl)}
            if under:
                m[under] = Solid()
            out.append((f"{top_display} {Halftone(lvl).coverage(top_lay):.0%} over {under or 'field'}",
                        Recipe.of(m)))
    # 3. Line gratings: every orientation the process allows an edge at,
    #    pitches up from the finest each layer draws to the coarsest the
    #    swatch still shows in colour. The finest metal reaches the finest
    #    pitch; the top metal is the brightest.
    for layer, pitches in ((fine, fine_pitches), (top, top_pitches)):
        for angle in angles:
            for p in pitches:
                if p <= visible:
                    out.append((f"{layer} grating {p:.2f} um {angle} deg",
                                Recipe.of({layer: Grating(p, angle)})))
    # 4. Posts (2-D gratings), on the finest metal.
    for p in _pitches(fine_pitches[0] + LATTICE_UM, POST_PITCHES):
        if p <= visible:
            out.append((f"{fine} posts {p:.2f} um", Recipe.of({fine: Posts(p)})))
    # 5. Mixed: a diagonal grating on the finest metal over a solid mid-stack
    #    tone, axis-parallel where the process allows no diagonal.
    tilt = next((angle for angle in angles if angle not in (0, 90)), angles[0])
    fine_display = fine_lay.display_name
    mid_display = proc.layers[mid].display_name
    for i in MIXED_PITCHES:
        p = fine_pitches[i]
        m = {fine: Grating(p, tilt)}
        if mid != fine:
            m[mid] = Solid()
        out.append((f"{fine_display} grating {p} um over field / {mid_display} tone", Recipe.of(m)))
    return out


def _period(lay, pat) -> float:
    """The period of ``pat`` on ``lay`` in um; a solid has none."""
    if isinstance(pat, Grating):
        return pat.actual(lay)[0]
    if isinstance(pat, Posts):
        pat = pat._ht(lay)
    if isinstance(pat, Halftone):
        return pat._geometry(lay)[1] * lay.process.dbu_um
    return 0.0


def swatch_pixel_um(proc: Process) -> float:
    """The swatch's pixel on ``proc``: gf180mcuD's, unless a layer's minimum
    width or space needs a larger one for the legaliser."""
    need = max(max(lay.min_width, lay.min_space) for lay in proc.layers.values())
    return max(PIXEL_UM, round(proc.snap_up(need) * proc.dbu_um, 6))


def swatch_tile_um(proc: Process) -> float:
    """The swatch's tile on ``proc``: gf180mcuD's, unless its coarsest
    recipe needs a larger one to hold ``TILE_PERIODS`` periods of itself."""
    coarsest = max(_period(proc.layer(name), pat) for _, rec in catalogue(proc) for name, pat in rec.items)
    return max(TILE_UM, round(TILE_PERIODS * coarsest, 6))


def swatch_size(proc: Process, tile_um: float | None = None, pixel_um: float | None = None) -> tuple[int, int]:
    """The swatch's tile side and gap in pixels on ``proc``: a tile of
    ``tile_um`` (the process's own unless given) in whole pixels, rounded up
    so it holds at least that, and ``GAP_UM`` between tiles, at least a pixel."""
    pixel = pixel_um or swatch_pixel_um(proc)
    tile = max(1, math.ceil((tile_um or swatch_tile_um(proc)) / pixel - 1e-9))
    return tile, max(1, round(GAP_UM / pixel))


def swatch_grid(proc: Process, tile_px: int = 24, gap_px: int = 6, cols: int = COLS):
    """Recipe per pixel for the swatch, plus the tile key."""
    cat = catalogue(proc)
    rows = (len(cat) + cols - 1) // cols
    step = tile_px + gap_px
    h, w = rows * step + gap_px, cols * step + gap_px
    grid = np.empty((h, w), dtype=object)
    key = []
    for i, (name, rec) in enumerate(cat):
        r, c = divmod(i, cols)
        y, x = gap_px + r * step, gap_px + c * step
        grid[y:y + tile_px, x:x + tile_px] = rec
        key.append({"index": i, "row": r, "col": c, "name": name})
    return grid, key


def corner_swatch_grid(
    proc: Process,
    size_px: int = 220,
    tile_px: int = 10,
    gap_px: int = 3,
    margin_px: int = 3,
    pixel_um: float = 0.8,
):
    """Upper-right triangular staircase of all catalogue recipes for the NE corner marker pocket.

    At the default 220 x 220 pixels (176.0 x 176.0 um at 0.8 um/px), a 15-step
    upper-right staircase holds 15 * 16 / 2 = 120 square 8.0 x 8.0 um tiles on
    a 10.4 um pitch (all 118 catalogue recipes of gf180mcuD), with every tile and its 2.4 um
    PMNDMY/OBS staircase halo strictly inside ``x + y >= 180.8 um > 176.0 um``.
    """
    cat = catalogue(proc)
    step = tile_px + gap_px
    max_steps = (size_px - 2 * margin_px - 2 * tile_px) // step + 1
    slots = [
        (row_step, col_from_right)
        for row_step in range(max_steps)
        for col_from_right in range(max_steps - row_step - 1, -1, -1)
    ]
    if len(slots) < len(cat):
        raise ValueError(
            f"corner swatch staircase fits {len(slots)} tiles, catalogue needs {len(cat)}"
        )

    grid = np.empty((size_px, size_px), dtype=object)
    key = []
    for idx, (name, rec) in enumerate(cat):
        j, i = slots[idx]
        r0 = margin_px + j * step
        c1 = size_px - margin_px - i * step
        c0 = c1 - tile_px
        grid[r0 : r0 + tile_px, c0:c1] = rec
        key.append(
            {
                "index": idx,
                "row_from_top": j,
                "col_from_right": i,
                "x_um": [round(c0 * pixel_um, 3), round(c1 * pixel_um, 3)],
                "y_um": [
                    round((size_px - (r0 + tile_px)) * pixel_um, 3),
                    round((size_px - r0) * pixel_um, 3),
                ],
                "name": name,
            }
        )

    # Non-overlapping Manhattan staircase boxes covering every tile + margin_px halo
    w_um = round(size_px * pixel_um, 6)
    keepout_boxes: list[tuple[float, float, float, float]] = []
    for idx_i, i in enumerate(range(max_steps - 1, -1, -1)):
        c1 = size_px - margin_px - i * step
        c0 = c1 - tile_px
        max_j = max_steps - 1 - i
        r1_bottom = margin_px + max_j * step + tile_px
        bx0 = round((c0 - margin_px) * pixel_um, 3)
        bx1 = w_um if i == 0 else round(((c1 + gap_px) - margin_px) * pixel_um, 3)
        by0 = round((size_px - r1_bottom - margin_px) * pixel_um, 3)
        by1 = w_um
        keepout_boxes.append((bx0, by0, bx1, by1))

    return grid, key, keepout_boxes
