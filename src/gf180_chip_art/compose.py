"""From an image and an artwork spec to a recipe per pixel.

An artwork spec (YAML) names the source image, the physical size and pixel
pitch, and a list of *inks*. Each pixel of the image is given to the ink
whose ``match`` colour is nearest (CIE Lab), and the ink says what every
layer does there. Inks are where strategies mix: one ink can put a grating on
Metal5 over a solid Metal2 tone, its neighbour a halftone glow on Metal4.

A pattern parameter can also follow the pixel: ``halftone: luma`` sets each
pixel's coverage from its lightness, quantised to ``levels`` steps, which
turns soft edges such as a neon glow into a dot gradient.

The layers an ink names are those of a process
(:class:`~gf180_chip_art.process.Process`), which the spec names by its
``process`` key: a description file's path or a shipped name, gf180mcuD when
it names none. The loaded spec carries the process. An optional ``nofill``
list selects per-metal markers in place of the process's default fill exclusion.

``forbid`` names layers the build may not use: metals of the process, or
``fill_exclusion`` for its fill-exclusion marker. A forbidden metal gets no
shapes and no LEF obstruction, and an ink that needs one fails, naming it. A
forbidden ``fill_exclusion`` leaves the marker out of the GDS, so nothing
keeps the die's dummy fill off the macro. ``cover`` is covering metal the
previews assume over the whole artwork, layer to pattern: fill or power
straps the integrating die draws. The build draws none of it; each view gets
a second preview, ``*.covered.png``, which is a prediction like the first.

Example::

    name: owl
    image: owl.png
    width_um: 240
    pixel_um: 0.8
    crop: auto
    process: gf180mcuD
    forbid: [Metal5, fill_exclusion]
    cover: {Metal4: {grating: {pitch: 50, angle: 90, duty: 0.042}}}
    inks:
      - name: outline
        match: ["#3ad8ff"]
        layers: {Metal1: solid}
      - name: glow
        match: ["#0d3a4a"]
        layers: {Metal3: {halftone: luma, levels: 6, range: [0.1, 0.6]}}
      - name: background
        match: ["#14171c"]
        layers: {}
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml
from PIL import Image

from . import optics
from .patterns import Grating, Halftone, Pattern, Posts, Recipe, Solid
from .process import DEFAULT_PROCESS, Process


def _hex(c: str) -> np.ndarray:
    c = c.lstrip("#")
    return np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], dtype=float) / 255.0


def parse_pattern(spec, proc: Process, layer_name: str = "", design: "optics.View | None" = None,
                  notes: list | None = None) -> tuple[Pattern | None, dict]:
    """-> (fixed pattern, or None if it follows the pixel; per-pixel options)
    for the layer ``layer_name`` of ``proc``.

    A grating may give ``colour`` instead of ``pitch``: the pitch is then
    solved for the spec's design view (see :func:`optics.tune_grating`)."""
    if spec == "solid" or spec is True:
        return Solid(), {}
    if not isinstance(spec, dict):
        raise ValueError(f"cannot read pattern {spec!r}")
    if "halftone" in spec:
        lvl = spec["halftone"]
        cell = spec.get("cell", 0.0)
        cell = 0.0 if isinstance(cell, dict) else float(cell)
        if isinstance(spec.get("cell"), dict):
            # A lattice pitch tuned like a grating: the dots then diffract the
            # same colour as the strokes they surround, instead of a stray one.
            c = spec["cell"]
            if design is None:
                raise ValueError("a colour-tuned halftone cell needs an oblique design view")
            t = optics.tune_grating(_hex(c["colour"]), proc.layer(layer_name), 90, design, 0.5,
                                    int(c.get("order", 0)))
            cell = float(t.pitch_um)
            if notes is not None:
                notes.append({"layer": layer_name, "colour": c["colour"], "halftone_cell_um": cell,
                              "order": t.order, "wavelength_nm": float(t.wavelength_nm),
                              "other_visible_orders": list(t.other_visible_orders)})
        if lvl == "luma":
            return None, {"cell": cell,
                          "levels": int(spec.get("levels", 6)),
                          "range": tuple(spec.get("range", (0.0, 1.0)))}
        return Halftone(float(lvl), cell), {}
    if "grating" in spec:
        g = spec["grating"]
        angle, duty = int(g.get("angle", 0)), float(g.get("duty", 0.5))
        if "colour" in g:
            if design is None:
                raise ValueError("a colour-tuned grating needs an oblique design view")
            t = optics.tune_grating(_hex(g["colour"]), proc.layer(layer_name), angle, design, duty,
                                    int(g.get("order", 0)))
            if notes is not None:
                notes.append({"layer": layer_name, "colour": g["colour"], "angle": angle,
                              "pitch_um": float(t.pitch_um), "order": t.order,
                              "wavelength_nm": float(t.wavelength_nm),
                              "other_visible_orders": list(t.other_visible_orders)})
            return Grating(float(t.pitch_um), angle, duty), {}
        return Grating(float(g["pitch"]), angle, duty), {}
    if "posts" in spec:
        g = spec["posts"]
        return Posts(float(g["pitch"]), float(g.get("size", 0.0))), {}
    raise ValueError(f"unknown pattern {spec!r}")


@dataclass
class Ink:
    name: str
    match: list[np.ndarray]
    fixed: dict[str, Pattern] = field(default_factory=dict)
    varying: dict[str, dict] = field(default_factory=dict)


@dataclass
class ArtSpec:
    name: str
    image: Path
    width_um: float
    pixel_um: float
    process: Process  # the layers the inks name are its layers
    crop: str = "auto"
    threshold: float = 0.06  # luma above which a pixel counts as artwork, for crop
    margin_um: float = 2.0
    inks: list[Ink] = field(default_factory=list)
    views: list[optics.View] = field(default_factory=list)
    passivation: tuple[float, float] | None = None
    cell: str = ""
    size_um: tuple[float, float] | None = None  # fixed macro size; art is fitted and centred
    source_size_um: tuple[float, float] | None = None  # optional pre-crop canvas before tight_ink_crop
    tight_ink_crop: bool = False  # crop recipe grid to non-empty ink pixels
    corner_bevel: dict | None = None  # bevel-safe PMNDMY/OBS staircase spec for SE/NW padring corners
    resample: str = "lanczos"  # "nearest" for key-colour images, where blends must not appear
    tuning: list = field(default_factory=list)
    forbid: tuple[str, ...] = ()  # layers this build may not use: metals, or fill_exclusion
    cover: dict[str, Pattern] = field(default_factory=dict)  # covering metal the previews assume
    nofill: tuple[str, ...] | None = None

    def __post_init__(self):
        self.passivation = self.process.passivation_nm if self.passivation is None else tuple(self.passivation)

    @staticmethod
    def load_all(path: Path, process: str | Path | None = None) -> list["ArtSpec"]:
        """Every build a spec file asks for: the spec itself, or one per entry
        of its ``variants`` map (name -> overrides such as ``size_um`` and
        ``pixel_um``). Each variant's cell is ``<cell>_<name>``.

        All are for one process: ``process`` when given, else the spec's
        ``process`` key, a shipped name or a description file beside the
        spec, else :data:`~gf180_chip_art.process.DEFAULT_PROCESS`."""
        path = Path(path)
        raw = yaml.safe_load(path.read_text())
        variants = raw.pop("variants", None)
        if process is None:
            proc = Process.load(raw.get("process", DEFAULT_PROCESS), relative_to=path.parent)
        else:
            proc = Process.load(process)
        if not variants:
            return [ArtSpec._from(raw, path, proc)]
        base_cell = raw.get("cell", f"gf180_chip_art__{raw['name']}")
        out = []
        for vname, over in variants.items():
            r = dict(raw)
            r.update(over or {})
            r["cell"] = f"{base_cell}_{vname}"
            out.append(ArtSpec._from(r, path, proc))
        return out

    @staticmethod
    def _from(raw: dict, path: Path, proc: Process) -> "ArtSpec":
        base = Path(path).parent
        views = [optics.View(**v) for v in raw.get("views", [{"mode": "brightfield"}])]
        design = next((v for v in views if v.mode == "oblique" and not v.ring), None)
        tuning: list = []
        listed = raw.get("forbid") or []
        if isinstance(listed, str) or not isinstance(listed, (list, tuple)):
            raise ValueError(f"'forbid' must be a list of layer names, not {listed!r}")
        nofill = raw.get("nofill")
        if nofill is not None:
            proc.fill_markers(nofill, listed)
            nofill = tuple(nofill)
        forbid = proc.forbidden(listed)
        cover = {}
        for lname, pspec in (raw.get("cover") or {}).items():
            proc.layer(lname)
            pat, _ = parse_pattern(pspec, proc, lname, design, tuning)
            if pat is None:
                raise ValueError(f"covering metal on {lname} does not follow the pixel; give it a fixed pattern")
            cover[lname] = pat
        inks = []
        for i in raw["inks"]:
            ink = Ink(i["name"], [_hex(c) for c in i.get("match", [])])
            if "auto" in i:
                raise ValueError(f"ink {i['name']!r}: the auto ink mode was removed; "
                                 "give the ink layers instead")
            for lname, pspec in (i.get("layers") or {}).items():
                proc.layer(lname)
                if lname in forbid:
                    raise ValueError(f"ink {i['name']!r} needs {lname}, which this build forbids")
                pat, var = parse_pattern(pspec, proc, lname, design, tuning)
                if pat is not None:
                    ink.fixed[lname] = pat
                else:
                    ink.varying[lname] = var
            inks.append(ink)
        return ArtSpec(
            name=raw["name"], image=base / raw["image"], width_um=float(raw.get("width_um", 0)),
            pixel_um=float(raw["pixel_um"]), process=proc, crop=raw.get("crop", "auto"),
            threshold=float(raw.get("threshold", 0.06)),
            margin_um=float(raw.get("margin_um", 2.0)), inks=inks, views=views,
            passivation=raw.get("passivation"),
            cell=raw.get("cell", f"gf180_chip_art__{raw['name']}"), tuning=tuning,
            size_um=tuple(float(v) for v in raw["size_um"]) if "size_um" in raw else None,
            source_size_um=tuple(float(v) for v in raw["source_size_um"]) if "source_size_um" in raw else None,
            tight_ink_crop=bool(raw.get("tight_ink_crop", False)),
            corner_bevel=dict(raw["corner_bevel"]) if "corner_bevel" in raw and raw["corner_bevel"] else None,
            resample=raw.get("resample", "lanczos"),
            forbid=tuple(sorted(forbid)), cover=cover, nofill=nofill)


def load_pixels(spec: ArtSpec) -> np.ndarray:
    """RGB float image at the target pixel grid, cropped as asked."""
    img = Image.open(spec.image).convert("RGBA")
    bg = Image.new("RGBA", img.size, (0, 0, 0, 255))
    img = Image.alpha_composite(bg, img).convert("RGB")
    a = np.asarray(img, dtype=float) / 255.0
    if spec.crop == "auto":
        luma = a @ np.array([0.2126, 0.7152, 0.0722])
        ys, xs = np.nonzero(luma > spec.threshold)
        if len(xs):
            pad = 2
            a = a[max(ys.min() - pad, 0):ys.max() + pad + 1, max(xs.min() - pad, 0):xs.max() + pad + 1]
    h, w = a.shape[:2]
    pix = spec.process.snap(spec.pixel_um) * spec.process.dbu_um
    target_size = spec.source_size_um or spec.size_um
    if target_size:
        # Largest art that fits the fixed macro inside its margin.
        room_w = (target_size[0] - 2 * spec.margin_um) / pix
        room_h = (target_size[1] - 2 * spec.margin_um) / pix
        k = min(room_w / w, room_h / h)
        px_w, px_h = max(1, int(w * k)), max(1, int(h * k))
    else:
        px_w = max(1, int(round(spec.width_um / pix)))
        px_h = max(1, int(round(h * px_w / w)))
    filt = {"lanczos": Image.LANCZOS, "nearest": Image.NEAREST}[spec.resample]
    im = Image.fromarray((a * 255).astype(np.uint8)).resize((px_w, px_h), filt)
    return np.asarray(im, dtype=float) / 255.0


def compose(spec: ArtSpec):
    """Return the recipe and ink index grids for the spec's image."""
    px = load_pixels(spec)
    lab = optics.srgb_to_lab(px)
    h, w = px.shape[:2]
    # Nearest ink by Lab distance to any of its match colours.
    best = np.full((h, w), np.inf)
    which = np.full((h, w), -1, dtype=int)
    for k, ink in enumerate(spec.inks):
        for c in ink.match:
            d = np.linalg.norm(lab - optics.srgb_to_lab(c), axis=-1)
            closer = d < best
            best[closer] = d[closer]
            which[closer] = k
    luma = px @ np.array([0.2126, 0.7152, 0.0722])
    recipes = np.empty((h, w), dtype=object)
    for k, ink in enumerate(spec.inks):
        sel = which == k
        if not sel.any():
            continue
        if not ink.varying:
            rec = Recipe.of(ink.fixed) if ink.fixed else None
            recipes[sel] = rec if rec is not None else None
            continue
        # Per-pixel parameters: quantise, then build one recipe per level.
        levels = {}
        for lname, var in ink.varying.items():
            lo, hi = var["range"]
            t = np.clip((luma - lo) / max(hi - lo, 1e-9), 0, 1)
            levels[lname] = np.round(t * var["levels"]).astype(int)
        for idx in zip(*np.nonzero(sel)):
            m = dict(ink.fixed)
            for lname, var in ink.varying.items():
                q = levels[lname][idx]
                if q <= 0:
                    continue
                m[lname] = Halftone(q / var["levels"], var["cell"])
            recipes[idx] = Recipe.of(m) if m else None
    if spec.tight_ink_crop:
        mask = np.frompyfunc(lambda x: x is not None, 1, 1)(recipes).astype(bool)
        ys, xs = np.nonzero(mask)
        if len(xs):
            y0, y1 = int(ys.min()), int(ys.max()) + 1
            x0, x1 = int(xs.min()), int(xs.max()) + 1
            recipes = recipes[y0:y1, x0:x1]
            which = which[y0:y1, x0:x1]
    return recipes, which
