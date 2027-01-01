"""``chip-art`` command line.

    chip-art build art/owl/owl.yaml                   # GDS + LEF + views + previews
    chip-art swatch -o art/swatch/build               # the calibration swatch
    chip-art swatch --process sg13g2                  # ... for another process
    chip-art corner-swatch -o art/corner_swatch/build # NE corner marker-pocket swatch
    chip-art catalogue                                # list catalogue recipes
    chip-art score PHOTO REPORT --corners ... --capture capture.yaml
                                                      # read a photographed swatch

Every command builds for a process: the spec's own (``process:`` in the
YAML, else gf180mcuD) for ``build``, else ``--process``, which takes a
shipped name or the path of a description file. The swatch is named after
its process (``gf180_chip_art__swatch``, ``sg13g2_swatch``, ...) and, unless
``--tile-um`` or ``--pixel-um`` says otherwise, takes the pixel and tile the
process's rules call for.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import optics
from .process import DEFAULT_PROCESS, Process


def _process_arg(parser, default: str | None) -> None:
    """``--process``: a shipped name or a description file; ``default`` names
    what applies without it."""
    help_ = "process to build for: a shipped name or a description file"
    parser.add_argument("--process", default=default, metavar="NAME_OR_FILE",
                        help=help_ + (f" (default: {default})" if default else ", instead of the spec's own"))


def _size_arg(parser, name: str, what: str) -> None:
    """``--<name>-um``: the swatch's own for the process unless given."""
    parser.add_argument(f"--{name}-um", type=float, default=None, metavar="UM",
                        help=f"{what} (default: the swatch's own for the process)")


def _score(a) -> int:
    from .score import ScoreError, load_mapping, score

    try:
        rule = load_mapping(a.distinct_rule, "distinct rule") if a.distinct_rule else {}
        for key, value in (("metric", a.distinct_metric), ("min_distance", a.distinct_distance),
                           ("min_tiles", a.distinct_min_tiles)):
            if value is not None:
                rule[key] = value
        try:
            corners = [[float(n) for n in pair.split(",")] for pair in a.corners]
        except ValueError:
            raise ScoreError("corners: give each as X,Y in pixels") from None
        result = score(a.photo, a.report, corners, load_mapping(a.capture, "capture"), rule)
        if a.out and result["simulated"] and "measurements" in a.out.resolve().parts:
            raise ScoreError("a simulated result must not be written under measurements/")
        text = json.dumps(result, indent=2, default=str, allow_nan=False) + "\n"
    except ValueError as err:
        print(f"chip-art score: {err}", file=sys.stderr)
        return 2
    if a.out:
        a.out.write_text(text, encoding="utf-8")
        print(json.dumps({"provenance": result["provenance"], **result["summary"],
                          "distinct_colours": result["distinct_colours"]["count"]}))
    else:
        sys.stdout.write(text)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="chip-art", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build an artwork from its YAML spec")
    b.add_argument("spec", type=Path)
    b.add_argument("-o", "--out", type=Path, help="output dir (default: <spec dir>/build)")
    _process_arg(b, None)
    s = sub.add_parser("swatch", help="build the calibration swatch")
    s.add_argument("-o", "--out", type=Path, default=Path("art/swatch/build"))
    _process_arg(s, DEFAULT_PROCESS)
    _size_arg(s, "tile", "tile side")
    _size_arg(s, "pixel", "pixel")
    cs = sub.add_parser("corner-swatch", help="build the NE corner marker-pocket calibration swatch")
    cs.add_argument("-o", "--out", type=Path, default=Path("art/corner_swatch/build"))
    _process_arg(cs, DEFAULT_PROCESS)
    cs.add_argument("--size-um", type=float, default=176.0)
    cs.add_argument("--tile-um", type=float, default=8.0)
    cs.add_argument("--gap-um", type=float, default=2.4)
    cs.add_argument("--margin-um", type=float, default=2.4)
    cs.add_argument("--pixel-um", type=float, default=0.8)
    cat = sub.add_parser("catalogue", help="list the catalogue recipes")
    _process_arg(cat, DEFAULT_PROCESS)
    sc = sub.add_parser("score", help="compare a photographed swatch with the optics model",
                        description="A per-tile diagnostic; see README, 'Scoring a photograph'.")
    sc.add_argument("photo", type=Path, help="8-bit RGB photograph (PNG, JPEG or TIFF)")
    sc.add_argument("report", type=Path, help="a rectangular swatch build report, art/swatch/build/<cell>.json")
    sc.add_argument("--corners", nargs=4, required=True, metavar="X,Y",
                    help="macro outline corners in the photo: top-left, top-right, bottom-right, "
                         "bottom-left of the design (pixels, x right, y down)")
    sc.add_argument("--capture", type=Path, required=True, help="capture metadata, YAML or JSON")
    sc.add_argument("--distinct-rule", type=Path, help="YAML or JSON overriding the T6 default for diagnostics")
    sc.add_argument("--distinct-metric", choices=("uv", "xy"))
    sc.add_argument("--distinct-distance", type=float)
    sc.add_argument("--distinct-min-tiles", type=int)
    sc.add_argument("-o", "--out", type=Path, help="result JSON (default: stdout)")
    a = ap.parse_args(argv)

    if a.cmd == "build":
        from .build import build, corner_bevel_boxes
        from .compose import ArtSpec, compose

        for spec in ArtSpec.load_all(a.spec, process=a.process):
            proc = spec.process
            recipes, which = compose(spec)
            counts = {ink.name: int((which == k).sum()) for k, ink in enumerate(spec.inks)}
            keepout = corner_bevel_boxes(spec.size_um, spec.corner_bevel) if (spec.corner_bevel and spec.size_um) else None
            extra = {"ink_pixels": counts, "grating_tuning": spec.tuning}
            info = build(recipes, spec.cell, spec.pixel_um, spec.margin_um, spec.views,
                         optics.Stack(proc, passivation=spec.passivation),
                         a.out or a.spec.parent / "build", proc,
                         extra=extra,
                         size_um=spec.size_um,
                         keepout_boxes_um=keepout,
                         forbid=spec.forbid, cover=spec.cover, nofill=spec.nofill)
            print(json.dumps({k: info[k] for k in ("cell", "size_um", "gds")}))
            for lay in info["layers"]:
                print(f"  {lay['layer']}: {lay['coverage_of_used_area']:.0%} metal, "
                      f"{lay['slot_cuts']} slot cuts, {lay['polygons_removed_by_legaliser']} removed "
                      f"({lay['area_removed_by_legaliser_um2']} um2)")
        return 0
    if a.cmd == "swatch":
        from .build import build
        from .swatch import swatch_cell, swatch_grid, swatch_pixel_um, swatch_size, swatch_views

        proc = Process.load(a.process)
        pixel = a.pixel_um or swatch_pixel_um(proc)
        tile_px, gap_px = swatch_size(proc, a.tile_um, pixel)
        grid, key = swatch_grid(proc, tile_px=tile_px, gap_px=gap_px)
        info = build(grid, swatch_cell(proc), pixel, 2.0, swatch_views(), optics.Stack(proc),
                     a.out, proc, extra={"key": key})
        print(json.dumps({k: info[k] for k in ("cell", "size_um", "gds")}))
        return 0
    if a.cmd == "corner-swatch":
        from .build import build
        from .swatch import corner_swatch_grid, swatch_views

        proc = Process.load(a.process)
        size_px = max(1, round(a.size_um / a.pixel_um))
        tile_px = max(1, round(a.tile_um / a.pixel_um))
        gap_px = max(1, round(a.gap_um / a.pixel_um))
        margin_px = max(1, round(a.margin_um / a.pixel_um))
        grid, key, keepout_boxes = corner_swatch_grid(
            proc,
            size_px=size_px,
            tile_px=tile_px,
            gap_px=gap_px,
            margin_px=margin_px,
            pixel_um=a.pixel_um,
        )
        info = build(
            grid,
            "gf180_chip_art__corner_swatch",
            a.pixel_um,
            0.0,
            swatch_views(),
            optics.Stack(proc),
            a.out,
            proc,
            extra={"key": key},
            size_um=(a.size_um, a.size_um),
            keepout_boxes_um=keepout_boxes,
        )
        print(json.dumps({k: info[k] for k in ("cell", "size_um", "gds")}))
        return 0
    if a.cmd == "score":
        return _score(a)
    if a.cmd == "catalogue":
        from .swatch import catalogue

        proc = Process.load(a.process)
        for i, (name, rec) in enumerate(catalogue(proc)):
            desc = ", ".join(f"{l}: {p.describe(proc.layer(l))}" for l, p in rec.items)
            print(f"{i:3d}  {name:40s} {desc}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
