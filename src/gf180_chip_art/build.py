"""Write an artwork as a hard macro: GDS, LEF, blackbox Verilog, empty
Liberty, predicted-appearance previews and a JSON report.

The macro has the same shape as the wafer.space template's own logo
(``ip/gf180mcu_ws_ip__logo``), so it drops into a LibreLane ``MACROS`` entry
the same way: a PR boundary, a fill-exclusion layer to keep dummy fill out
(0/0 and 152/5 on gf180mcuD), and an OBS on every metal so the router stays
clear. Which layers those are, the grid and the database unit are the
process's (:class:`~gf180_chip_art.process.Process`), passed in with the
artwork.

A build may forbid layers (``forbid``, :meth:`~gf180_chip_art.process.Process.forbidden`):
a shuttle's allowlist or the integrating design may keep some for itself. A
forbidden metal gets no shapes and no LEF obstruction; a forbidden
``fill_exclusion`` leaves the marker out, so the die's fill may cover the art.
A preview may assume covering metal (``cover``): resolved over the recipe
grid, it hides the art where it falls, and nothing in the macro changes with it.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import klayout.db as db
import numpy as np
from PIL import Image

from . import optics
from .legalize import legalize
from .patterns import Pattern, Recipe, Solid
from .process import Process

# A GDSII record's length is a two-byte count of its own bytes, header
# included, and a reader that keeps that count signed takes no record above
# 0x7FFF bytes. An XY record is a four-byte header and eight bytes a
# coordinate, and KLayout repeats a polygon's first point to close it, so
# 4094 is the most hull vertices a polygon can have and still be one record:
# 4095 points, 32764 bytes. KLayout's own reader takes a longer record's
# length as unsigned, which is how deepai_200 came to carry a polygon of
# 4240 vertices while passing every check here; a reader that keeps the
# length signed cannot read that record. So a committed macro may not carry
# a record above the bound: write_macro splits polygons at it, and
# tests/test_committed_macros.py reads every committed GDS's records raw.
GDS2_MAX_RECORD_BYTES = 0x7FFF
GDS2_MAX_VERTEX_COUNT = (GDS2_MAX_RECORD_BYTES - 4) // 8 - 1


def corner_bevel_boxes(size_um: tuple[float, float], bevel: dict) -> list[tuple[float, float, float, float]]:
    """Build non-overlapping Manhattan PMNDMY/OBS staircase boxes clearing a 45-degree corner pad bevel."""
    w_um, h_um = (Decimal(str(n)) for n in size_um)
    step_um = Decimal(str(bevel.get("step_um", 2.0)))
    if step_um <= 0:
        raise ValueError("corner_bevel step_um must be positive")
    corner = bevel["corner"].lower()
    zero = Decimal(0)
    boxes: list[tuple[Decimal, Decimal, Decimal, Decimal]] = []
    x = zero
    if corner == "se":
        max_yx = Decimal(str(bevel["max_y_minus_x"]))
        while x < w_um:
            y_cap = min(h_um, x + max_yx)
            if y_cap == h_um:
                boxes.append((x, zero, w_um, h_um))
                break
            x_next = min(w_um, x + step_um)
            if y_cap > 0:
                boxes.append((x, zero, x_next, y_cap))
            x = x_next
    elif corner == "nw":
        max_xy = Decimal(str(bevel["max_x_minus_y"]))
        while x < w_um:
            x_next = min(w_um, max_xy if x < max_xy else x + step_um)
            y_floor_right = max(zero, x_next - max_xy)
            if y_floor_right < h_um:
                boxes.append((x, y_floor_right, x_next, h_um))
            x = x_next
    else:
        raise ValueError(f"unsupported corner_bevel corner {corner!r}")
    return [(float(x0), float(y0), float(x1), float(y1)) for x0, y0, x1, y1 in boxes]


def write_macro(cell: str, shapes: dict[str, db.Region], size_px: tuple[int, int],
                pixel_um: float, margin_um: float, outdir: Path, proc: Process,
                size_um: tuple[float, float] | None = None,
                keepout_boxes_um: list[tuple[float, float, float, float]] | None = None,
                forbid=(), nofill=None) -> dict:
    """Write the GDS, LEF, blackbox Verilog and empty Liberty of ``shapes``
    (per layer of ``proc``) as the macro ``cell``.

    ``forbid`` names layers this build may not use (:meth:`Process.forbidden`):
    a forbidden metal gets no obstruction in the LEF and a shape on one is an
    error, not a silent drop; a forbidden ``fill_exclusion`` leaves the
    process's fill-exclusion marker out of the GDS, so nothing keeps the die's
    dummy fill off the macro. A ``nofill`` selection replaces the default
    markers with those named by the build."""
    forbidden = proc.forbidden(forbid)
    markers = proc.fill_markers(nofill, forbidden)
    drawn = sorted(set(shapes) & forbidden)
    if drawn:
        raise ValueError(f"{', '.join(drawn)}: forbidden in this build, but drawn")
    px = proc.snap(pixel_um)
    margin = proc.snap(margin_um)
    art_w, art_h = size_px[1] * px, size_px[0] * px
    if size_um:
        w, h = proc.snap(size_um[0]), proc.snap(size_um[1])
        if art_w + 2 * margin > w or art_h + 2 * margin > h:
            raise ValueError(f"art {art_w * proc.dbu_um} x {art_h * proc.dbu_um} um does not fit {size_um}")
        g = proc.grid_dbu
        dx, dy = (w - art_w) // 2 // g * g, (h - art_h) // 2 // g * g
    else:
        w, h = art_w + 2 * margin, art_h + 2 * margin
        dx = dy = margin
    bound = db.Box(0, 0, w, h)
    if keepout_boxes_um is None:
        keepout = [bound]
    else:
        keepout = []
        for coords in keepout_boxes_um:
            box = db.Box(*(proc.snap(n) for n in coords))
            if box.area() > 0:
                keepout.append(box)

    outdir.mkdir(parents=True, exist_ok=True)
    ly = db.Layout()
    ly.dbu = proc.dbu_um
    top = ly.create_cell(cell)
    shift = db.Trans(dx, dy)
    for name, reg in shapes.items():
        li = ly.layer(*proc.layer(name).gds)
        top.shapes(li).insert(reg.transformed(shift))
    top.shapes(ly.layer(*proc.pr_boundary)).insert(bound)
    for pair in markers:
        fill = ly.layer(*pair)
        if keepout_boxes_um is None:
            top.shapes(fill).insert(bound)
        else:
            top.shapes(fill).insert(db.Region(keepout).merged())
    gds_path = outdir / f"{cell}.gds"
    opts = db.SaveLayoutOptions()
    opts.gds2_write_timestamps = False  # reproducible bytes
    opts.gds2_max_vertex_count = GDS2_MAX_VERTEX_COUNT  # every XY record fits a signed length
    ly.write(str(gds_path), opts)

    # Convert the same integer boxes used for GDS to exact decimal microns.
    # Retain three places for whole-nanometre layouts and print finer DBUs in full.
    dbu = Decimal(str(proc.dbu_um))
    places = max(3, -dbu.normalize().as_tuple().exponent)
    wu, hu = w * dbu, h * dbu
    rects_um = [[n * dbu for n in (box.left, box.bottom, box.right, box.top)] for box in keepout]
    rects_str = "".join(
        f"        RECT {x0:.{places}f} {y0:.{places}f} {x1:.{places}f} {y1:.{places}f} ;\n"
        for x0, y0, x1, y1 in rects_um
    )
    obs = "".join(f"      LAYER {m} ;\n{rects_str}" for m in proc.layers if m not in forbidden)
    (outdir / f"{cell}.lef").write_text(
        "VERSION 5.7 ;\n  NOWIREEXTENSIONATPIN ON ;\n  DIVIDERCHAR \"/\" ;\n"
        "  BUSBITCHARS \"[]\" ;\n"
        f"MACRO {cell}\n  CLASS BLOCK ;\n  FOREIGN {cell} ;\n  ORIGIN 0.000 0.000 ;\n"
        f"  SIZE {wu:.{places}f} BY {hu:.{places}f} ;\n  OBS\n{obs}  END\nEND {cell}\nEND LIBRARY\n")
    (outdir / f"{cell}.v").write_text(f"(* blackbox *)\nmodule {cell};\nendmodule\n")
    (outdir / f"{cell}.lib").write_text(
        f"library ({cell}) {{\n  cell ({cell}) {{\n  }}\n}}\n")
    info = {"cell": cell, "size_um": [float(wu), float(hu)], "gds": gds_path.name,
            "forbidden_layers": sorted(forbidden)}
    if nofill is not None:
        info["nofill"] = list(nofill)
    if keepout_boxes_um is not None:
        info["keepout_boxes_um"] = [[float(n) for n in rect] for rect in rects_um]
    return info


def covering(shape: tuple[int, int], pixel_um: float, proc: Process, cover: dict[str, Pattern]) -> dict[str, np.ndarray]:
    """Per recipe pixel, the fraction of its area that the covering metal
    ``cover`` lays over the artwork, layer by layer.

    Each cover pattern is rendered over the whole art area, row 0 at the top
    as the recipe grid is, and every piece is cut by each pixel box it
    touches: a strap wider than a pixel comes out as the pixels it covers,
    and a screen finer than one as its area coverage."""
    h, w = shape
    p = proc.snap(pixel_um)
    art = db.Region(db.Box(0, 0, w * p, h * p))
    out = {}
    for name, pat in cover.items():
        frac = np.zeros((h, w))
        for poly in pat.render(art, proc.layer(name)).each():
            b = poly.bbox()
            region = db.Region(poly)
            rows = range(max(0, (h * p - b.top) // p), min(h - 1, (h * p - b.bottom - 1) // p) + 1)
            cols = range(max(0, b.left // p), min(w - 1, (b.right - 1) // p) + 1)
            for r in rows:
                for c in cols:
                    piece = region & db.Region(db.Box(c * p, (h - 1 - r) * p, (c + 1) * p, (h - r) * p))
                    frac[r, c] += piece.area() / p ** 2
        out[name] = frac
    return out


def preview(recipes: np.ndarray, view: optics.View, stack: optics.Stack,
            scale: int = 1, cover: dict[str, np.ndarray] | None = None) -> tuple[Image.Image, float]:
    """Predicted appearance. Bright field is shown at absolute exposure (a
    perfect mirror is white); oblique views are auto-exposed so the brightest
    1% of the artwork is near white, and the gain used is returned so the
    report can say how faint the effect really is.

    ``cover`` (from :func:`covering`) is assumed covering metal: over the
    fraction of a pixel it covers, that pixel shows the covering layer as
    flat metal, and the rest of the pixel the recipe."""
    cache = {}
    h, w = recipes.shape
    xyz = np.zeros((h, w, 3))
    for idx, rec in np.ndenumerate(recipes):
        rec = _EMPTY if rec is None else rec
        if rec not in cache:
            cache[rec] = optics.spectrum_to_xyz(optics.recipe_spectrum(rec, view, stack))
        xyz[idx] = cache[rec]
    for name in stack.process.layers:  # bottom to top, so the topmost cover wins
        if name in (cover or {}):
            flat = optics.spectrum_to_xyz(optics.recipe_spectrum(Recipe.of({name: Solid()}), view, stack))
            c = cover[name][..., None]
            xyz = c * flat + (1.0 - c) * xyz
    gain = view.exposure
    if view.mode != "brightfield":
        y99 = float(np.percentile(xyz[..., 1], 99.5))
        gain = view.exposure * (0.8 / y99 if y99 > 1e-6 else 1.0)
    out = np.zeros((h, w, 3))
    rgb_cache = {}
    for idx in np.ndindex(h, w):
        key = xyz[idx].tobytes()
        if key not in rgb_cache:
            rgb_cache[key] = optics.xyz_to_srgb(xyz[idx], exposure=gain)
        out[idx] = rgb_cache[key]
    img = Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8))
    if scale > 1:
        img = img.resize((w * scale, h * scale), Image.NEAREST)
    return img, gain


_EMPTY = Recipe.of({})


def build(recipes: np.ndarray, cell: str, pixel_um: float, margin_um: float,
          views: list[optics.View], stack: optics.Stack, outdir: Path, proc: Process,
          extra: dict | None = None, size_um: tuple[float, float] | None = None,
          keepout_boxes_um: list[tuple[float, float, float, float]] | None = None,
          forbid=(), cover: dict[str, Pattern] | None = None, nofill=None) -> dict:
    """Legalise ``recipes`` on the layers of ``proc``, write the macro
    ``cell`` under ``outdir`` with a preview per view, and return the report
    written beside them as ``<cell>.json``.

    ``forbid`` is the build's forbidden layers (:meth:`Process.forbidden`).
    ``cover`` is covering metal the previews assume over the art, layer to
    pattern; with it every view gets a second preview,
    ``<cell>.preview-<i>.covered.png``, a prediction like the first. The GDS,
    LEF, Verilog and Liberty do not change with it."""
    if stack.process != proc or stack.process.top_down != proc.top_down:
        raise ValueError("the optical stack must describe the same process as the macro geometry")
    forbidden = proc.forbidden(forbid)
    described = [f"{name}: {pat.describe(proc.layer(name))}" for name, pat in sorted((cover or {}).items())]
    masks = covering(recipes.shape, pixel_um, proc, cover) if cover else {}
    shapes, reports = legalize(recipes, pixel_um, proc, forbidden)
    info = dict(extra or {})
    info.update(write_macro(cell, shapes, recipes.shape, pixel_um, margin_um, outdir, proc, size_um,
                            keepout_boxes_um, forbidden, nofill=nofill))
    scale = max(1, 600 // max(recipes.shape))
    previews = []
    for i, v in enumerate(views):
        name = f"{cell}.preview-{i}.png"
        img, gain = preview(recipes, v, stack, scale)
        img.save(outdir / name)
        previews.append({"file": name, "view": v.label(), "exposure_gain": round(gain, 2),
                         "covering_metal": [], "prediction": True})
        if not masks:
            continue
        name = f"{cell}.preview-{i}.covered.png"
        img, gain = preview(recipes, v, stack, scale, masks)
        img.save(outdir / name)
        previews.append({"file": name, "view": v.label(), "exposure_gain": round(gain, 2),
                         "covering_metal": described, "prediction": True})
    info.update({
        "process": proc.name,
        "pixel_um": proc.snap(pixel_um) * proc.dbu_um,
        "pixels": list(recipes.shape),
        "passivation_assumed_nm": list(stack.passivation),
        # Written only when the stack has one, so reports without it are unchanged.
        **({} if stack.top_film is None else {"top_film_assumed": stack.top_film.as_dict()}),
        "layers": [{
            "layer": r.layer, "coverage_of_used_area": round(r.coverage, 4),
            "slot_cuts": r.slots, "polygons_removed_by_legaliser": r.removed,
            "area_removed_by_legaliser_um2": round(r.removed_area, 3),
            "patterns": r.patterns} for r in reports],
        "previews": previews,
    })
    (outdir / f"{cell}.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n")
    return info
