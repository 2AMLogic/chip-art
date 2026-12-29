"""Tabulated refractive indices of the supported optical reflectors."""

import numpy as np


# Rows are [wavelength_nm, n, k].
# Rakic aluminium and Green silicon.
_AL = np.array([[380, .43, 4.62], [420, .53, 5.12], [460, .64, 5.62], [500, .77, 6.08],
                [540, .93, 6.55], [580, 1.10, 7.01], [620, 1.31, 7.48], [660, 1.56, 7.92],
                [700, 1.83, 8.31], [740, 2.12, 8.62], [780, 2.40, 8.80]])
_SI = np.array([[380, 6.71, 1.01], [420, 4.93, 0.17], [460, 4.62, 0.11], [500, 4.30, 0.073],
                [540, 4.12, 0.042], [580, 3.99, 0.029], [620, 3.91, 0.020], [660, 3.85, 0.015],
                [700, 3.79, 0.012], [740, 3.75, 0.009], [780, 3.71, 0.007]])

# Copper: P. B. Johnson and R. W. Christy, "Optical constants of the noble
# metals", Phys. Rev. B 6, 4370 (1972), doi:10.1103/PhysRevB.6.4370, room
# temperature; the tabulated points bracketing 380-780 nm, as published by
# refractiveindex.info (CC0, database/data/main/Cu/nk/Johnson.yml).
_CU = np.array([[367.9, 1.36, 1.975], [381.5, 1.33, 2.045], [397.4, 1.32, 2.116], [413.3, 1.28, 2.207],
                [430.5, 1.25, 2.305], [450.9, 1.24, 2.397], [471.4, 1.25, 2.483], [495.9, 1.22, 2.564],
                [520.9, 1.18, 2.608], [548.6, 1.02, 2.577], [582.1, 0.70, 2.704], [616.8, 0.30, 3.205],
                [659.5, 0.22, 3.747], [704.5, 0.21, 4.205], [756.0, 0.24, 4.665], [821.1, 0.26, 5.180]])


def _tab(t, wl):
    return np.interp(wl, t[:, 0], t[:, 1]) - 1j * np.interp(wl, t[:, 0], t[:, 2])


MATERIALS = {"Al": lambda wl: _tab(_AL, wl), "Cu": lambda wl: _tab(_CU, wl), "Si": lambda wl: _tab(_SI, wl)}
