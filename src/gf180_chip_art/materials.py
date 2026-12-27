"""Tabulated refractive indices of the supported optical reflectors."""

import numpy as np


# Rakic aluminium and Green silicon.
_AL = np.array([[380, .43, 4.62], [420, .53, 5.12], [460, .64, 5.62], [500, .77, 6.08],
                [540, .93, 6.55], [580, 1.10, 7.01], [620, 1.31, 7.48], [660, 1.56, 7.92],
                [700, 1.83, 8.31], [740, 2.12, 8.62], [780, 2.40, 8.80]])
_SI = np.array([[380, 6.71, 1.01], [420, 4.93, 0.17], [460, 4.62, 0.11], [500, 4.30, 0.073],
                [540, 4.12, 0.042], [580, 3.99, 0.029], [620, 3.91, 0.020], [660, 3.85, 0.015],
                [700, 3.79, 0.012], [740, 3.75, 0.009], [780, 3.71, 0.007]])


def _tab(t, wl):
    return np.interp(wl, t[:, 0], t[:, 1]) - 1j * np.interp(wl, t[:, 0], t[:, 2])


MATERIALS = {"Al": lambda wl: _tab(_AL, wl), "Si": lambda wl: _tab(_SI, wl)}
