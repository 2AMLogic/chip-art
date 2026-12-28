"""Simulated photographs of a swatch, to test ``score`` with.

Each tile is painted the colour the optics model predicts for its recipe,
seen in perspective, then exposed, white balanced, blurred, given seeded
Gaussian noise and encoded to 8 bits. It shares the scorer's model, so it
tests the reading of an image, **not** whether the model matches silicon.
Every file it writes is tagged as simulated, and it is never a measurement.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, PngImagePlugin

from . import optics
from .score import SIMULATED_TAG, Swatch, homography, model_rgb, project, srgb_encode, white_rgb

# Where the outline's corners (TL, TR, BR, BL) fall, as fractions of the image
# width and height: a tilted, slightly rotated view.
CORNERS = ((0.07, 0.10), (0.91, 0.05), (0.96, 0.93), (0.04, 0.87))


@dataclass
class Shot:
    """One simulated capture. ``view`` and ``kelvin`` are the true ones; the
    capture description handed to the scorer may state others."""

    view: optics.View = field(default_factory=lambda: optics.View(mode="oblique", elevation=60, azimuth=0))
    kelvin: float = 5600.0
    width: int = 1400  # image width in pixels
    corners: tuple = CORNERS
    exposure: float = 1.0  # 1 puts the brightest tile channel at 0.8 of full scale
    wb_gains: tuple = (1.0, 1.0, 1.0)  # the camera's white balance, on the image and the white card
    blur_px: float = 0.0  # Gaussian sigma
    noise: float = 0.0  # Gaussian sigma, in linear full-scale units
    seed: int = 0


def _blur(img: np.ndarray, sigma: float) -> np.ndarray:
    r = int(math.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    for axis in (0, 1):
        pad = [(r, r) if a == axis else (0, 0) for a in range(3)]
        view = np.lib.stride_tricks.sliding_window_view(np.pad(img, pad, mode="edge"), k.size, axis=axis)
        img = view @ k
    return img


def render(sw: Swatch, shot: Shot, recipes: dict | None = None):
    """(8-bit sRGB image, outline corners in pixels, white-card 8-bit RGB).

    ``recipes`` replaces the recipe *painted* on the given tile indices (a
    wrong pitch, two tiles swapped); the key the scorer reads stays fixed."""
    wu, hu = sw.size_um
    w = shot.width
    height = round(w * hu / wu)
    corners = np.array(shot.corners) * (w, height)
    h = homography([(0, 0), (wu, 0), (wu, hu), (0, hu)], corners)
    stack = optics.Stack(sw.process, passivation=tuple(sw.report["passivation_assumed_nm"]))
    colours = np.array([model_rgb(optics.recipe_spectrum((recipes or {}).get(i, rec), shot.view, stack),
                                  shot.kelvin)[0] for i, (_, rec) in enumerate(sw.recipes)])
    # Exposure is set on the swatch as designed, so corrupting a tile cannot change it.
    designed = np.array([model_rgb(optics.recipe_spectrum(rec, shot.view, stack), shot.kelvin)[0]
                         for _, rec in sw.recipes])
    peak = float((designed * shot.wb_gains).max()) or 1.0
    colours = colours * shot.wb_gains * (0.8 * shot.exposure / peak)

    cols, rows = np.meshgrid(np.arange(w) + 0.5, np.arange(height) + 0.5)
    um = project(np.linalg.inv(h), np.stack([cols, rows], axis=-1))
    img = np.full((height, w, 3), 0.002)
    for i, (x0, y0, x1, y1) in enumerate(sw.rects_um):
        img[(um[..., 0] >= x0) & (um[..., 0] < x1) & (um[..., 1] >= y0) & (um[..., 1] < y1)] = colours[i]
    if shot.blur_px:
        img = _blur(img, shot.blur_px)
    if shot.noise:
        img = img + np.random.default_rng(shot.seed).normal(0.0, shot.noise, img.shape)
    out = np.round(srgb_encode(img) * 255).astype(np.uint8)
    card = white_rgb(shot.kelvin) * shot.wb_gains
    card = np.round(srgb_encode(0.7 * card / card.max()) * 255).astype(int)
    return out, corners, card.tolist()


def capture_for(shot: Shot, card) -> dict:
    """The capture description that states ``shot`` truthfully."""
    return {
        "provenance": "simulated",
        "view": {"mode": shot.view.mode, "elevation": shot.view.elevation,
                 "azimuth": shot.view.azimuth, "ring": shot.view.ring},
        "na": shot.view.na,
        "illuminant": {"type": "planckian", "kelvin": shot.kelvin},
        "exposure": {"simulated_gain": shot.exposure},
        "encoding": "srgb",
        "white_reference": {"rgb": list(card)},
    }


def save(img: np.ndarray, path: str | Path) -> None:
    """Write ``img`` as a PNG tagged as simulated."""
    if Path(path).suffix.lower() != ".png":
        raise ValueError("simulated photographs require a .png filename for tagged PNG output")
    info = PngImagePlugin.PngInfo()
    info.add_text(SIMULATED_TAG, "simulated photograph from the optics model; not a measurement")
    Image.fromarray(img).save(path, format="PNG", pnginfo=info)
