#!/usr/bin/env python3
"""Run ``chip-art score`` over simulated photographs of the four swatches.

Every input is simulated from the optics model, so the known reference for a
tile is the model's own dominant wavelength for the true view and recipe.
Prints the Markdown tables the README summarises; ``--json`` keeps the
per-tile numbers. Seeded, so a rerun repeats it.

    python3 scripts/score_sweep.py [--json sweep.json]
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import tempfile
from pathlib import Path

import numpy as np

from gf180_chip_art import optics, photosim, score

BUILD = Path(__file__).resolve().parents[1] / "art" / "swatch" / "build"
CELLS = ("gf180_chip_art__swatch", "sg13g2_swatch", "sg13cmos5l_swatch", "sky130A_swatch")
AZIMUTHS = (0, 45)
SEED = 84

BASE = photosim.Shot(blur_px=1.0, noise=0.003, seed=SEED)


def _view(shot, **kw):
    return dataclasses.replace(shot.view, **kw)


def conditions():
    """(label, shot changes, capture overrides, corner error px, white error).

    Shot changes are what really happened and the scorer is told the truth
    about them; the last three are errors in what the scorer is told."""
    yield "baseline", {}, {}, 0, None
    for x in (0.1, 0.25, 0.5, 1.5, 3.0):
        yield f"exposure x{x:g}", {"exposure": x}, {}, 0, None
    for s in (3.0, 6.0, 10.0):
        yield f"blur sigma {s:g} px", {"blur_px": s}, {}, 0, None
    for n in (0.01, 0.03, 0.1):
        yield f"noise sigma {n:g}", {"noise": n}, {}, 0, None
    for w in (700, 350, 200):
        yield f"image {w} px wide", {"width": w}, {}, 0, None
    yield "camera white balance 1.3, 1, 0.7 (card agrees)", {"wb_gains": (1.3, 1.0, 0.7)}, {}, 0, None
    for e in (0.05, 0.1, 0.2):
        yield f"white card red +{e:.0%}, blue -{e:.0%}", {}, {}, 0, (1 + e, 1.0, 1 - e)
    for px in (4, 10, 20):
        yield f"corner error up to {px} px", {}, {}, px, None
    for k in (4500, 3200):
        yield f"true lamp {k} K, stated 5600 K", {"kelvin": float(k)}, {"illuminant": 5600.0}, 0, None
    for d in (2, 5):
        yield f"true elevation {60 + d} deg, stated 60", {"elevation": 60 + d}, {"elevation": 60}, 0, None
    for d in (5, 10):
        yield f"true azimuth {d} deg off", {"azimuth_off": d}, {"azimuth_off": d}, 0, None
    for na in (0.15, 0.25):
        yield f"true NA {na:g}, stated 0.05", {"na": na}, {"na": 0.05}, 0, None


def run_one(cell, azimuth, cond, tmp):
    label, changes, told, corner_px, white_error = cond
    report = BUILD / f"{cell}.json"
    sw = score.load_swatch(report)
    stated_view = _view(BASE, azimuth=float(azimuth))
    true_view = dataclasses.replace(
        stated_view, elevation=changes.get("elevation", stated_view.elevation),
        azimuth=azimuth + changes.get("azimuth_off", 0), na=changes.get("na", stated_view.na))
    shot = dataclasses.replace(BASE, view=true_view, **{k: v for k, v in changes.items()
                                                        if k not in ("elevation", "azimuth_off", "na")})
    img, corners, card = photosim.render(sw, shot)
    photo = tmp / "shot.png"
    photosim.save(img, photo)
    cap = photosim.capture_for(dataclasses.replace(shot, view=stated_view), card)
    if "illuminant" in told:
        cap["illuminant"]["kelvin"] = told["illuminant"]
    if white_error:
        lin = score.srgb_decode(np.array(card) / 255) * white_error
        cap["white_reference"]["rgb"] = np.round(score.srgb_encode(lin) * 255).astype(int).tolist()
    if corner_px:
        rng = np.random.default_rng(SEED)
        corners = np.clip(corners + rng.uniform(-corner_px, corner_px, corners.shape), 0,
                          (img.shape[1], img.shape[0]))
    result = score.score(photo, report, corners, cap)

    # The reference is the model for what was really photographed.
    stack = optics.Stack(sw.process, passivation=tuple(sw.report["passivation_assumed_nm"]))
    tiles = []
    for e in result["gratings"]:
        ref = score.predict(sw, e["index"], true_view, shot.kelvin, stack)
        error = (abs(e["image_nm"] - ref["nm"])
                 if e["usable"] and not ref["reasons"] else None)
        tiles.append({"index": e["index"], "name": e["name"], "usable": e["usable"], "reasons": e["reasons"],
                      "error_nm": None if error is None else round(float(error), 1),
                      "within_15nm": e["within_15nm"]})
    return {"cell": cell, "azimuth": azimuth, "condition": label, "tiles": tiles,
            "distinct_colours": result["distinct_colours"]["count"]}


def summarise(runs):
    """Pool the per-tile numbers of ``runs``."""
    tiles = [t for r in runs for t in r["tiles"]]
    errors = np.array([t["error_nm"] for t in tiles if t["error_nm"] is not None])
    return {"tiles": len(tiles), "usable": sum(t["usable"] for t in tiles),
            "median": float(np.median(errors)) if errors.size else None,
            "max": float(errors.max()) if errors.size else None,
            "over": int((errors > score.LIMIT_NM).sum()),
            "failed": sum(t["within_15nm"] is False for t in tiles)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path, help="write every per-tile number here")
    a = ap.parse_args()
    runs = []
    with tempfile.TemporaryDirectory() as tmp:
        for cond in conditions():
            for cell in CELLS:
                for az in AZIMUTHS:
                    runs.append(run_one(cell, az, cond, Path(tmp)))
    if a.json:
        a.json.write_text(json.dumps({"provenance": "simulated", "runs": runs}, indent=1) + "\n")

    def fmt(v):
        return "–" if v is None else f"{v:.1f}"

    base = [r for r in runs if r["condition"] == "baseline"]
    base_usable = summarise(base)["usable"]
    print("All numbers are SIMULATED.\n")
    print("| Condition | Usable of tile-views | Median error nm | Max error nm | Error > 15 nm "
          "| Scored as over 15 nm | Lost / gained vs baseline |")
    print("|---|---|---|---|---|---|---|")
    ok = {(r["cell"], r["azimuth"], t["index"]) for r in base for t in r["tiles"] if t["usable"]}
    for label, *_ in conditions():
        sel = [r for r in runs if r["condition"] == label]
        s = summarise(sel)
        now = {(r["cell"], r["azimuth"], t["index"]) for r in sel for t in r["tiles"] if t["usable"]}
        print(f"| {label} | {s['usable']} / {s['tiles']} | {fmt(s['median'])} | {fmt(s['max'])} "
              f"| {s['over']} | {s['failed']} | {len(ok - now)} / {len(now - ok)} |")

    print(f"\nBaseline, by swatch and azimuth ({base_usable} usable):\n")
    print("| Swatch | Azimuth | Usable / grating tiles | Max error nm | Distinct colours | Why unusable |")
    print("|---|---|---|---|---|---|")
    for r in base:
        s = summarise([r])
        why = {}
        for t in r["tiles"]:
            if not t["usable"]:
                first = t["reasons"][-1]
                why[first] = why.get(first, 0) + 1
        print(f"| {r['cell']} | {r['azimuth']} | {s['usable']} / {s['tiles']} | {fmt(s['max'])} "
              f"| {r['distinct_colours']} | {', '.join(f'{k} {v}' for k, v in sorted(why.items()))} |")

    print("\nTiles with no usable wavelength at either azimuth (baseline):\n")
    for cell in CELLS:
        pair = [r for r in base if r["cell"] == cell]
        never = [a["name"] for a, b in zip(pair[0]["tiles"], pair[1]["tiles"])
                 if not a["usable"] and not b["usable"]]
        print(f"- {cell} ({len(never)}): {'; '.join(never)}")


if __name__ == "__main__":
    main()
