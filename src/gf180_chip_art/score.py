"""Read the calibration swatch from a photograph and compare it with the model.

``chip-art score`` takes a photograph, one rectangular swatch build report
(``art/swatch/build/<cell>.json``), the four corners of the macro outline in
the photograph and a capture description, and writes one entry per
line-grating tile: the dominant wavelength read from the image, the one the
optics model predicts for the same recipe and view, and their difference.

This per-tile diagnostic supplies data for the gf180mcuD silicon rows.
T6 uses the default colour count for one oblique view of the swatch. An
artwork has no tile key to fix its samples, so it cannot score T6. T7 needs a
usable pair for every grating except tiles 115, 116 and 117, which solid Metal3
hides, and every usable pair within 15 nm. A null comparison leaves that
tile unverified in this view. Both rows require the silicon
photograph and its setup under ``measurements/``. Simulations cannot qualify.

The colour basis, the same for the image and the model:

1. linear RGB with the sRGB primaries, as a camera records it: a colour
   outside the sRGB gamut has its negative channels clipped to 0;
2. divided channel by channel by the linear RGB of a neutral, spectrally flat
   white reference under the same illuminant (von Kries white balance), so
   that white sits at D65;
3. converted to CIE 1931 xy, and from there to the dominant wavelength seen
   from D65 and the excitation purity.

Only chromaticity is compared, so the exposure of the photograph and of the
white reference may differ; the camera's white balance setting may not.
Unlike :func:`~gf180_chip_art.optics.dominant_wavelength`, a neutral colour
or a non-spectral purple has no wavelength here: it is reported as unusable.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml
from PIL import Image

from . import optics
from .optics import srgb_decode, srgb_encode
from .patterns import Grating
from .process import Film, Process
from .swatch import COLS, catalogue, swatch_cell

LIMIT_NM = 15.0  # T7's stretch value, applied here tile by tile
SIMULATED_TAG = "chip-art-simulated"  # PNG text chunk the simulator writes
ENCODINGS = ("srgb", "linear")
KELVIN_RANGE = (2500.0, 7500.0)  # Planckian illuminants the model comparison supports

# Sampling and usability. Changing one changes which tiles can pass, so every
# result records them.
INNER = 0.6  # the central fraction of a tile's side that is sampled
MIN_PIXELS = 25  # fewer image pixels than this inside it: undersampled
CLIP_FRACTION = 0.01  # this fraction of samples at full scale in any channel: clipped
DARK_LEVEL = 0.02  # brightest mean linear channel below this (of 1.0): too dark
MIN_PURITY = 0.15  # excitation purity below this: too neutral to have a hue
PRIMARY_LEVEL = 0.03  # two channels below this share of the third: stuck on a gamut primary
MODEL_DARK_Y = 1e-6  # predicted luminance below this: the model expects no light

# T6 uses DEFAULT_RULE. Other settings are for diagnostic comparisons.
DISTINCT_RULES = {"uv": 0.04, "xy": 0.05}  # metric -> default minimum distance
DEFAULT_RULE = {"metric": "uv", "min_distance": DISTINCT_RULES["uv"], "min_tiles": 1}

_RGB_TO_XYZ = np.linalg.inv(optics._M)
D65 = (_RGB_TO_XYZ @ np.ones(3))[:2] / (_RGB_TO_XYZ @ np.ones(3)).sum()
_LOCUS_NM = np.arange(400.0, 661.0, 1.0)  # where the analytic CMF fit is faithful
_LOCUS = optics.cmf(_LOCUS_NM)
_LOCUS = _LOCUS[:, :2] / _LOCUS.sum(axis=1, keepdims=True)


class ScoreError(ValueError):
    """An input the scorer refuses: no result is written."""


# -- colour --------------------------------------------------------------------
def model_rgb(spectrum, kelvin: float) -> tuple[np.ndarray, float]:
    """(linear sRGB as a camera records it, luminance) of a reflectance
    spectrum under a Planckian source; a perfect mirror has luminance 1."""
    ill, cmf = optics.illuminant(kelvin=kelvin), optics.cmf()
    xyz = (ill[:, None] * cmf * np.asarray(spectrum)[:, None]).sum(axis=0) / (ill * cmf[:, 1]).sum()
    return np.clip(optics._M @ xyz, 0.0, None), float(xyz[1])


def white_rgb(kelvin: float) -> np.ndarray:
    """The model's white reference: a flat reflector under the illuminant."""
    return model_rgb(np.ones_like(optics.WL), kelvin)[0]


def chromaticity(rgb) -> np.ndarray | None:
    """CIE xy of white-balanced linear sRGB; None for black."""
    xyz = _RGB_TO_XYZ @ np.clip(rgb, 0.0, None)
    return None if xyz.sum() <= 1e-12 else xyz[:2] / xyz.sum()


def wavelength(xy) -> tuple[float | None, float]:
    """(dominant wavelength in nm, excitation purity) of ``xy`` seen from D65.
    The wavelength is None where the ray from white meets no part of the
    spectral locus: white itself, and the purples."""
    d = np.asarray(xy) - D65
    if np.hypot(*d) < 1e-9:
        return None, 0.0
    a, e = _LOCUS[:-1], np.diff(_LOCUS, axis=0)
    w = a - D65
    den = d[0] * e[:, 1] - d[1] * e[:, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0]) / den  # along the ray, 1 at xy
        u = (w[:, 0] * d[1] - w[:, 1] * d[0]) / den  # along the locus segment
    hit = np.flatnonzero((np.abs(den) > 1e-15) & (t > 0) & (u >= -1e-9) & (u <= 1 + 1e-9))
    if not hit.size:
        # A purple: purity is measured to the line of purples instead.
        a0, ee = _LOCUS[0] - D65, _LOCUS[-1] - _LOCUS[0]
        t0 = (a0[0] * ee[1] - a0[1] * ee[0]) / (d[0] * ee[1] - d[1] * ee[0])
        return None, float(1.0 / t0)
    i = hit[np.argmax(t[hit])]
    return float(_LOCUS_NM[i] + u[i]), float(1.0 / t[i])


def is_primary(rgb) -> bool:
    """Whether two channels are (nearly) empty. Every colour beyond that
    corner of the gamut records the same, so its wavelength says nothing."""
    s = np.sort(np.clip(rgb, 0.0, None))
    return bool(s[1] <= PRIMARY_LEVEL * s[2])


# -- the swatch ----------------------------------------------------------------
@dataclass(frozen=True)
class Swatch:
    """A rectangular swatch report checked against its process's catalogue."""

    report: dict
    process: Process
    recipes: list  # (name, Recipe), in key order
    size_um: tuple[float, float]
    rects_um: list  # per tile (x0, y0, x1, y1), x right and y down from the top-left outline corner

    def stack(self) -> optics.Stack:
        """The optical stack the report's previews were predicted with. A
        report without ``top_film_assumed`` was built with no top film,
        whatever the process describes now."""
        film = self.report.get("top_film_assumed")
        return optics.Stack(self.process, passivation=tuple(self.report["passivation_assumed_nm"]),
                            top_film=None if film is None else Film.from_dict(film, "report"))

    def gratings(self) -> list[int]:
        """The line-grating tiles, mixed recipes included."""
        return [i for i, (_, rec) in enumerate(self.recipes)
                if any(isinstance(pat, Grating) for _, pat in rec.items)]


def load_swatch(path: str | Path) -> Swatch:
    path = Path(path)

    def bad(why):
        return ScoreError(f"{path.name}: incompatible swatch report: {why}")

    try:
        rep = json.loads(path.read_text(encoding="utf-8"))
        proc = Process.load(rep["process"])
        key, cell, pixel = rep["key"], rep["cell"], float(rep["pixel_um"])
        (h, w), (wu, hu) = rep["pixels"], rep["size_um"]
        rep["passivation_assumed_nm"] = [float(n) for n in rep["passivation_assumed_nm"]]
        if "top_film_assumed" in rep:
            Film.from_dict(rep["top_film_assumed"], "top_film_assumed")
    except (OSError, KeyError, TypeError, ValueError) as err:
        raise bad(f"cannot read it ({err})") from None
    if cell != swatch_cell(proc):
        raise bad(f"cell {cell!r} is not {proc.name}'s rectangular swatch {swatch_cell(proc)!r}")
    cat = catalogue(proc)
    rows = (len(cat) + COLS - 1) // COLS
    expected = [{"index": i, "row": i // COLS, "col": i % COLS, "name": name} for i, (name, _) in enumerate(cat)]
    if key != expected:
        raise bad(f"its key does not match the {len(cat)}-recipe catalogue of {proc.name}")
    # pixels = (n * tile + (n + 1) * gap) along each side
    if rows == COLS:
        raise bad("a square grid does not determine the tile and gap")
    step, rem = divmod(w - h, COLS - rows)
    gap = w - COLS * step
    tile = step - gap
    if rem or gap < 1 or tile < 1 or h != rows * step + gap:
        raise bad(f"{w} x {h} pixels do not fit a {COLS} x {rows} tile grid")
    mx, my = (wu - w * pixel) / 2, (hu - h * pixel) / 2
    if mx < -1e-6 or my < -1e-6:
        raise bad("the art is larger than the macro outline")
    rects = []
    for k in expected:
        x0, y0 = mx + (gap + k["col"] * step) * pixel, my + (gap + k["row"] * step) * pixel
        rects.append((x0, y0, x0 + tile * pixel, y0 + tile * pixel))
    return Swatch(rep, proc, cat, (float(wu), float(hu)), rects)


# -- geometry ------------------------------------------------------------------
def homography(src, dst) -> np.ndarray:
    """The 3x3 projective map taking the four points ``src`` to ``dst``."""
    a, b = [], []
    for (x, y), (u, v) in zip(src, dst):
        a += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        b += [u, v]
    return np.append(np.linalg.solve(np.array(a, float), np.array(b, float)), 1.0).reshape(3, 3)


def project(h: np.ndarray, pts) -> np.ndarray:
    p = np.asarray(pts, float)
    q = p @ h[:, :2].T + h[:, 2]
    return q[..., :2] / q[..., 2:]


def check_corners(corners, image_size: tuple[int, int]) -> np.ndarray:
    """``corners`` as a 4x2 array: top-left, top-right, bottom-right,
    bottom-left of the macro outline as designed, in image coordinates
    (x right, y down, (0, 0) the outer corner of the first pixel)."""
    try:
        c = np.asarray(corners, dtype=float)
    except (TypeError, ValueError):
        c = np.empty(0)
    if c.shape != (4, 2) or not np.isfinite(c).all():
        raise ScoreError("corners: give four finite x,y pairs: top-left, top-right, bottom-right, bottom-left")
    w, h = image_size
    if (c < 0).any() or (c[:, 0] > w).any() or (c[:, 1] > h).any():
        raise ScoreError(f"corners: every corner must lie inside the {w} x {h} photograph")
    edges = np.roll(c, -1, axis=0) - c
    nxt = np.roll(edges, -1, axis=0)
    turn = edges[:, 0] * nxt[:, 1] - edges[:, 1] * nxt[:, 0]
    if not (turn > 1e-6).all():
        raise ScoreError("corners: they must make a convex quadrilateral in the order top-left, "
                         "top-right, bottom-right, bottom-left (clockwise on screen; a mirrored, "
                         "crossed or collinear order is refused)")
    return c


def sample_pixels(h: np.ndarray, rect, image_size) -> tuple[np.ndarray, np.ndarray]:
    """(rows, cols) of the image pixels whose centres fall in the central
    ``INNER`` part of the macro rectangle ``rect``; ``h`` maps macro um to
    image coordinates."""
    x0, y0, x1, y1 = rect
    dx, dy = (x1 - x0) * (1 - INNER) / 2, (y1 - y0) * (1 - INNER) / 2
    x0, x1, y0, y1 = x0 + dx, x1 - dx, y0 + dy, y1 - dy
    quad = project(h, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    lo = np.clip(np.floor(quad.min(axis=0)).astype(int), 0, None)
    hi = np.minimum(np.ceil(quad.max(axis=0)).astype(int), image_size)
    cols, rows = np.meshgrid(np.arange(lo[0], hi[0]), np.arange(lo[1], hi[1]))
    um = project(np.linalg.inv(h), np.stack([cols + 0.5, rows + 0.5], axis=-1))
    inside = (um[..., 0] >= x0) & (um[..., 0] <= x1) & (um[..., 1] >= y0) & (um[..., 1] <= y1)
    return rows[inside], cols[inside]


# -- capture metadata ------------------------------------------------------------
@dataclass(frozen=True)
class Capture:
    provenance: str  # "photograph" or "simulated"
    view: optics.View
    kelvin: float
    exposure: dict
    encoding: str
    white: dict  # {"rgb": [...]} or {"region": [x0, y0, x1, y1]}
    raw: dict


def _need(mapping, key, where):
    if not isinstance(mapping, dict) or mapping.get(key) is None:
        raise ScoreError(f"capture: missing {where}{key}")
    return mapping[key]


def _num(value, where, lo, hi):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise ScoreError(f"capture: {where} must be a number from {lo:g} to {hi:g}, not {value!r}")
    return float(value)


def _positive_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < math.inf


def parse_capture(raw: dict) -> Capture:
    """Every field is required: nothing about the setup is guessed."""
    provenance = _need(raw, "provenance", "")
    if provenance not in ("photograph", "simulated"):
        raise ScoreError("capture: provenance must be 'photograph' or 'simulated'")
    v = _need(raw, "view", "")
    mode = _need(v, "mode", "view.")
    if mode not in ("oblique", "brightfield"):
        raise ScoreError("capture: view.mode must be 'oblique' or 'brightfield'")
    ring = v.get("ring", False)
    if not isinstance(ring, bool):
        raise ScoreError("capture: view.ring must be a boolean (true or false)")
    kw = {"mode": mode, "na": _num(_need(raw, "na", ""), "na", 1e-3, 0.95)}
    if mode == "oblique":
        kw["elevation"] = _num(_need(v, "elevation", "view."), "view.elevation", 1, 89)
        kw["ring"] = ring
        if not ring:
            kw["azimuth"] = _num(_need(v, "azimuth", "view."), "view.azimuth", -360, 360)
    ill = _need(raw, "illuminant", "")
    if _need(ill, "type", "illuminant.") != "planckian":
        raise ScoreError("capture: unsupported illuminant: the model comparison supports only "
                         "{type: planckian, kelvin: ...}; LED and other measured spectra are not supported")
    kelvin = _num(_need(ill, "kelvin", "illuminant."), "illuminant.kelvin", *KELVIN_RANGE)
    exposure = _need(raw, "exposure", "")
    _need(exposure, "time_s" if provenance == "photograph" else "simulated_gain", "exposure.")
    for field in ("time_s", "iso", "f_number", "simulated_gain"):
        if field in exposure and not _positive_number(exposure[field]):
            raise ScoreError(f"capture: exposure.{field} must be a positive finite number")
    encoding = _need(raw, "encoding", "")
    if encoding not in ENCODINGS:
        raise ScoreError(f"capture: unsupported encoding {encoding!r}; supported: {', '.join(ENCODINGS)}")
    white = _need(raw, "white_reference", "")
    if not isinstance(white, dict) or len({"rgb", "region"} & set(white)) != 1:
        raise ScoreError("capture: white_reference needs exactly one of 'rgb' or 'region'")
    return Capture(provenance, optics.View(**kw), kelvin, exposure, encoding, white, raw)


def _check_source_rgb(img):
    """Check the source samples while the decoder still has its input layout."""
    if img.mode != "RGB":
        raise ScoreError(f"photograph: unsupported colour input {img.mode!r}: give a 3-channel 8-bit RGB image")
    if img.format == "PNG":
        # Both 8- and 16-bit truecolour open as RGB. The PNG decoder's raw
        # mode distinguishes RGB from RGB;16B until load() consumes the tile.
        eight_bit = bool(img.tile) and img.tile[0][3] == "RGB"
    elif img.format == "JPEG":
        eight_bit = img.bits == 8
    elif img.format == "TIFF":
        eight_bit = img.tag_v2.get(258) == (8, 8, 8)  # BitsPerSample
    else:
        raise ScoreError(f"photograph: cannot verify source depth for {img.format!r}; give an 8-bit RGB "
                         "PNG, JPEG or TIFF")
    if not eight_bit:
        raise ScoreError("photograph: source must have 8-bit RGB samples in each channel")


def load_photo(path: str | Path) -> tuple[np.ndarray, bool]:
    """(8-bit RGB array, whether the simulator made it)."""
    try:
        with Image.open(path) as img:
            _check_source_rgb(img)
            img.load()
            icc = img.info.get("icc_profile")
            if icc:
                from PIL import ImageCms

                name = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc)))
                if "srgb" not in name.lower():
                    raise ScoreError(f"photograph: embedded colour profile {name.strip()!r} is not sRGB; "
                                     "convert the image to sRGB first")
            if img.getexif().get(274, 1) != 1:
                raise ScoreError("photograph: it carries an EXIF rotation; save it upright and re-read the corners")
            return np.asarray(img), SIMULATED_TAG in img.info
    except ScoreError:
        raise
    except (OSError, ValueError) as err:
        raise ScoreError(f"photograph: cannot read {path}: {err}") from None


def _decode(px, encoding):
    v = np.asarray(px, float) / 255.0
    return srgb_decode(v) if encoding == "srgb" else v


def white_reference(cap: Capture, img: np.ndarray) -> np.ndarray:
    """The white reference's mean linear RGB, refused if clipped or dark."""
    if "rgb" in cap.white:
        px = np.asarray(cap.white["rgb"], dtype=float)
        if px.shape != (3,) or not ((px >= 0) & (px <= 255)).all():
            raise ScoreError("capture: white_reference.rgb must be three values from 0 to 255")
        px = px[None]
    else:
        try:
            x0, y0, x1, y1 = (int(n) for n in cap.white["region"])
        except (TypeError, ValueError):
            raise ScoreError("capture: white_reference.region must be [x0, y0, x1, y1] in image pixels") from None
        if not (0 <= x0 < x1 <= img.shape[1] and 0 <= y0 < y1 <= img.shape[0]):
            raise ScoreError("capture: white_reference.region does not lie inside the photograph")
        px = img[y0:y1, x0:x1].reshape(-1, 3)
    if (px >= 255).any(axis=1).mean() > CLIP_FRACTION:
        raise ScoreError("capture: the white reference is clipped")
    lin = _decode(px, cap.encoding).mean(axis=0)
    if lin.min() < DARK_LEVEL:
        raise ScoreError("capture: the white reference is too dark")
    return lin


# -- scoring -------------------------------------------------------------------
def predict(sw: Swatch, index: int, view: optics.View, kelvin: float, stack: optics.Stack) -> dict:
    """The model's side for one tile, on the module's colour basis."""
    rgb, lum = model_rgb(optics.recipe_spectrum(sw.recipes[index][1], view, stack), kelvin)
    bal = rgb / white_rgb(kelvin)
    xy = chromaticity(bal)
    nm, purity = (None, 0.0) if xy is None else wavelength(xy)
    reasons = []
    if lum < MODEL_DARK_Y:
        reasons, nm = ["model_no_light"], None
    elif is_primary(bal):
        reasons = ["model_gamut_primary"]
    elif purity < MIN_PURITY:
        reasons = ["model_low_purity"]
    elif nm is None:
        reasons = ["model_non_spectral"]
    return {"nm": nm, "purity": purity, "reasons": reasons}


def distinct_rule(spec: dict | None = None) -> dict:
    """The default counting rule with ``spec`` laid over it."""
    spec = dict(spec or {})
    unknown = set(spec) - set(DEFAULT_RULE)
    metric = spec.get("metric", DEFAULT_RULE["metric"])
    if unknown or metric not in DISTINCT_RULES:
        raise ScoreError(f"distinct rule: keys are {', '.join(DEFAULT_RULE)}; metric is one of "
                         f"{', '.join(DISTINCT_RULES)}")
    rule = {"metric": metric, "min_distance": DISTINCT_RULES[metric], "min_tiles": 1, **spec}
    d, n = rule["min_distance"], rule["min_tiles"]
    if not _positive_number(d):
        raise ScoreError("distinct rule: min_distance must be a positive finite number")
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ScoreError("distinct rule: min_tiles must be an integer of at least 1")
    return rule


def count_distinct(samples: list[tuple[int, np.ndarray]], rule: dict) -> list[dict]:
    """Leader clustering of (tile index, xy) in index order: a tile joins the
    first colour whose first tile is closer than ``min_distance`` in the
    metric (CIE 1976 u'v', or CIE 1931 xy), else it starts a colour. Colours
    with fewer than ``min_tiles`` tiles are not counted."""
    def point(xy):
        if rule["metric"] == "xy":
            return np.asarray(xy)
        x, y = xy
        return np.array([4 * x, 9 * y]) / (-2 * x + 12 * y + 3)

    groups: list[tuple[np.ndarray, list[int]]] = []
    for index, xy in sorted(samples, key=lambda s: s[0]):
        p = point(xy)
        for lead, members in groups:
            if np.hypot(*(p - lead)) < rule["min_distance"]:
                members.append(index)
                break
        else:
            groups.append((p, [index]))
    return [{"first_tile": m[0], "tiles": len(m)} for _, m in groups if len(m) >= rule["min_tiles"]]


def score(photo: str | Path, report: str | Path, corners, capture: dict,
          rule: dict | None = None) -> dict:
    """The machine-readable result described in the module's docstring."""
    sw = load_swatch(report)
    cap = parse_capture(capture)
    rule = distinct_rule(rule)
    img, tagged = load_photo(photo)
    size = (img.shape[1], img.shape[0])
    quad = check_corners(corners, size)
    wu, hu = sw.size_um
    h = homography([(0, 0), (wu, 0), (wu, hu), (0, hu)], quad)
    white = white_reference(cap, img)
    stack = sw.stack()
    gratings = set(sw.gratings())
    entries, colours = [], []
    for i, (name, _) in enumerate(sw.recipes):
        rows, cols = sample_pixels(h, sw.rects_um[i], size)
        reasons, mean, xy, nm, purity = [], None, None, None, None
        if rows.size < MIN_PIXELS:
            reasons.append("undersampled")
        if rows.size:
            px = img[rows, cols]
            mean = _decode(px, cap.encoding).mean(axis=0)
            if (px == 255).any(axis=1).mean() >= CLIP_FRACTION:
                reasons.append("clipped")
            if mean.max() < DARK_LEVEL:
                reasons.append("too_dark")
        usable_colour = not reasons
        if usable_colour:
            bal = mean / white
            xy = chromaticity(bal)
            colours.append((i, xy))
            nm, purity = wavelength(xy)
            if is_primary(bal):
                reasons.append("gamut_primary")
            elif purity < MIN_PURITY:
                reasons.append("low_purity")
            elif nm is None:
                reasons.append("non_spectral")
        if i not in gratings:
            continue
        model = predict(sw, i, cap.view, cap.kelvin, stack)
        reasons += model["reasons"]
        usable = not reasons
        diff = abs(nm - model["nm"]) if usable else None
        k = sw.report["key"][i]
        entries.append({
            "index": i, "name": name, "row": k["row"], "col": k["col"],
            "usable": usable, "reasons": reasons,
            "image_nm": nm, "model_nm": model["nm"], "abs_difference_nm": diff,
            "within_15nm": None if diff is None else bool(diff <= LIMIT_NM),
            "image_purity": None if purity is None else round(purity, 3),
            "model_purity": round(model["purity"], 3),
            "sample_pixels": int(rows.size),
            "sample_centre_px": [round(float(n), 2) for n in project(h, [
                (sw.rects_um[i][0] + sw.rects_um[i][2]) / 2, (sw.rects_um[i][1] + sw.rects_um[i][3]) / 2])],
        })
    if cap.view.mode == "oblique":
        groups = count_distinct(colours, rule)
        distinct = {"count": len(groups), "usable_samples": len(colours), "colours": groups}
    else:
        distinct = {"count": None, "reason": "the count is defined for one oblique view only"}
    # Keep the legacy JSON key "provisional" for callers that identify the default rule.
    distinct.update(rule=rule, provisional=rule == DEFAULT_RULE,
                    method="leader clustering in tile-index order over every tile that is "
                           "not undersampled, clipped or too dark")
    simulated = tagged or cap.provenance == "simulated"
    usable = [e for e in entries if e["usable"]]
    return {
        "provenance": "simulated" if simulated else "photograph",
        "simulated": simulated,
        "diagnostic": "per-tile comparison with the optics model; not a ratification or a score of T6 or T7",
        "swatch": {"cell": sw.report["cell"], "process": sw.process.name, "report": Path(report).name,
                   "report_sha256": hashlib.sha256(Path(report).read_bytes()).hexdigest()},
        "photograph": {"file": Path(photo).name, "sha256": hashlib.sha256(Path(photo).read_bytes()).hexdigest(),
                       "size_px": list(size)},
        "corners_px": quad.tolist(),
        "capture": cap.raw,
        "assumptions": {
            "view": cap.view.label(), "illuminant_kelvin": cap.kelvin,
            "passivation_assumed_nm": list(stack.passivation),
            **({} if stack.top_film is None else {"top_film_assumed": stack.top_film.as_dict()}),
            "white_reference_linear_rgb": [round(float(n), 4) for n in white],
            "colour_basis": "linear sRGB primaries, negative channels clipped, divided by the white "
                            "reference (white at D65), CIE 1931 xy, dominant wavelength from D65",
            "thresholds": {"limit_nm": LIMIT_NM, "inner_fraction": INNER, "min_pixels": MIN_PIXELS,
                           "clip_fraction": CLIP_FRACTION, "dark_level": DARK_LEVEL,
                           "min_purity": MIN_PURITY, "primary_level": PRIMARY_LEVEL},
        },
        "distinct_colours": distinct,
        "summary": {"grating_tiles": len(entries), "usable": len(usable),
                    "within_15nm": sum(e["within_15nm"] for e in usable),
                    "over_15nm": sum(not e["within_15nm"] for e in usable),
                    "unusable": len(entries) - len(usable)},
        "gratings": entries,
    }


def load_mapping(path: str | Path, what: str) -> dict:
    """A YAML or JSON mapping from ``path``."""
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as err:
        raise ScoreError(f"{what}: cannot read {path}: {err}") from None
    if not isinstance(raw, dict):
        raise ScoreError(f"{what}: {path} must hold a mapping")
    return raw
