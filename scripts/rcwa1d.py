"""1D rigorous coupled-wave analysis for a lamellar grating in classical mounting.

A small, self-contained Fourier-modal-method solver used by
``scripts/rcwa_benchmark.py`` to check the generator's grating model. It is
independent of ``gf180_chip_art.optics``: the two share only the tabulated
optical constants. The open-source solver ``grcwa`` cross-checks it where
grcwa's own formulation converges (see the benchmark).

The structure is a stack of layers between semi-infinite air above and a
semi-infinite substrate below. A layer is uniform or a lamellar grating of
period ``p`` along x, invariant along y, with its Fourier series truncated at
``2N + 1`` harmonics. Light comes in at ``theta`` from the normal in the xz
plane, so the two polarisations decouple:

* s: ``E`` along y (along the lines). The eigenvalue problem is
  ``d2/dz2 [Ey] = (Kx^2 - [eps]) [Ey]`` with ``[eps]`` the Laurent rule, the
  exact choice for a tangential field that is continuous across the lines.
* p: ``E`` in the plane of incidence, ``H`` along y. ``Hy`` and the normal
  displacement ``Dx`` are continuous across the lines, ``Ex`` is not. The
  eigenvalue problem is
  ``d2/dz2 [Hy] = [1/eps]^-1 (Kx [eps]^-1 Kx - I) [Hy]``, Li's factorisation
  rules (J. Opt. Soc. Am. A 13, 1870, 1996) for the binary lamellar grating:
  the inverse rule ``[1/eps]^-1`` for ``eps Ex = Dx``, since ``Dx`` is
  continuous along x, and ``[eps]^-1`` for the ``Ez`` term. ``[1/eps]`` also
  gives the admittance ``Ex = [1/eps] Dx``. The matrix is ``B^-1 C`` with
  ``B = [1/eps]`` and ``C = Kx [eps]^-1 Kx - I``, both symmetric, so it is
  solved through the similar matrix ``B^-1/2 C B^-1/2``, whose eigenvectors
  stay well conditioned. The truncated problem is self-adjoint for lossless
  layers, which is what the benchmark's energy check verifies (``R + T = 1``
  to 1e-14). The factorisation matters: with ``[eps]`` in place of
  ``[1/eps]^-1`` (and ``[eps]^-1`` as admittance) p does not converge on the
  benchmarked metal stacks.

Conventions: ``exp(-i omega t)``, so a passive medium has ``Im(eps) > 0`` and
``n + ik`` with ``k > 0``. Wavevectors are in units of ``k0 = 2 pi / lambda``,
lengths in units of ``1 / k0``. The in-plane wavevector of harmonic ``m`` is
``sin(theta) + m lambda / p``; harmonic ``-m`` leaves along the normal when
``lambda = p sin(theta) / m``.

Layers are joined with Redheffer's star product of scattering matrices, so
evanescent harmonics never appear as growing exponentials. Diffraction
efficiencies are powers relative to the incident power.
"""

from __future__ import annotations

import numpy as np


def lamellar_series(eps_line, eps_gap, duty):
    """Laurent coefficients ``f(m)`` of a permittivity that is ``eps_line``
    over a fraction ``duty`` of the period and ``eps_gap`` elsewhere."""
    def f(m):
        m = np.asarray(m)
        return (eps_line - eps_gap) * duty * np.sinc(m * duty) + np.where(m == 0, eps_gap, 0.0)
    return f


def _toeplitz(f, harmonics):
    reach = int(harmonics.max() - harmonics.min())
    coef = f(np.arange(-reach, reach + 1))
    return coef[reach + harmonics[:, None] - harmonics[None, :]]


def _layer_modes(layer, kx, harmonics, pol):
    """``(W, V, q)`` of one layer: ``W`` the eigenvectors (field per harmonic
    per mode), ``V = W diag(q)`` the matching state variable (``Hx`` for s,
    ``Dx`` for p), ``q`` the out-of-plane wavevectors of the forward modes."""
    n = len(kx)
    if layer[0] == "uniform":
        q = np.sqrt(layer[1] - kx ** 2 + 0j)
        W = np.eye(n, dtype=complex)
        # matching variable: Hx for s, Ex = (1/eps) Dx for p, both continuous
        # across the horizontal layer boundaries
        return W, W * (q / (1.0 if pol == "s" else layer[1]))[None, :], q
    eps_line, eps_gap, duty = layer[1:]
    f = lamellar_series(eps_line, eps_gap, duty)
    finv = lamellar_series(1.0 / eps_line, 1.0 / eps_gap, duty)
    Kx = np.diag(kx)
    if pol == "s":
        A = Kx @ Kx - _toeplitz(f, harmonics)
        lam, W = np.linalg.eig(A)
    else:
        # A = B^-1 C with B = [1/eps] and C = Kx [eps]^-1 Kx - I, both symmetric.
        # Solve through the similar matrix B^-1/2 C B^-1/2, whose eigenvectors
        # are orthogonal for lossless layers, then map back: W = B^-1/2 W~.
        B = _toeplitz(finv, harmonics)
        C = Kx @ np.linalg.inv(_toeplitz(f, harmonics)) @ Kx - np.eye(n)
        beta, U = np.linalg.eig(B)
        B_isqrt = (U * (beta ** -0.5)[None, :]) @ np.linalg.inv(U)
        lam, Wt = np.linalg.eig(B_isqrt @ C @ B_isqrt)
        W = B_isqrt @ Wt
    q = np.sqrt(-lam)
    # forward modes: propagating ones carry power up, evanescent ones decay up
    q = np.where((q.imag < 0) & (np.abs(q.real) < np.abs(q.imag)), -q, q)
    # s matches Hx = -d/dz' Ey / i; p matches Ex = [1/eps] Dx (Laurent rule:
    # Dx is continuous along x, 1/eps is not)
    admittance = np.eye(n) if pol == "s" else _toeplitz(finv, harmonics)
    return W, admittance @ W * q[None, :], q


def _interface(Wa, Va, Wb, Vb):
    """Scattering matrix of the boundary between layer ``a`` (above) and ``b``."""
    X = np.linalg.solve(Wa, Wb)
    Y = np.linalg.solve(Va, Vb)
    A, B = X + Y, X - Y
    Ai = np.linalg.inv(A)
    n = len(A)
    S11 = B @ Ai
    S12 = 0.5 * (A - B @ Ai @ B)
    S21 = 2.0 * Ai
    S22 = -Ai @ B
    return np.block([[S11, S12], [S21, S22]])


def _star(SA, SB):
    """Redheffer star product: ``SA`` above ``SB``."""
    n = SA.shape[0] // 2
    SA11, SA12 = SA[:n, :n], SA[:n, n:]
    SA21, SA22 = SA[n:, :n], SA[n:, n:]
    SB11, SB12 = SB[:n, :n], SB[:n, n:]
    SB21, SB22 = SB[n:, :n], SB[n:, n:]
    I = np.eye(n)
    T1 = np.linalg.solve(I - SB11 @ SA22, I)
    T2 = np.linalg.solve(I - SA22 @ SB11, I)
    return np.block([[SA11 + SA12 @ T1 @ SB11 @ SA21, SA12 @ T1 @ SB12],
                     [SB21 @ T2 @ SA21, SB22 + SB21 @ T2 @ SA22 @ SB12]])


def solve(layers, thicknesses, wavelength_over_period, theta_deg, pol, eps_substrate, N):
    """Diffraction efficiencies of harmonic ``m`` (reflected into air and
    transmitted into the substrate), relative to the incident power.

    ``layers`` is a list of ``("uniform", eps)`` or
    ``("grating", eps_line, eps_gap, duty)`` permittivity tuples (squared
    ``n + ik``), top first, with matching ``thicknesses`` in wavelengths.
    ``wavelength_over_period`` sets the harmonic spacing ``lambda / p`` of the
    in-plane wavevector. ``N`` is the harmonic cutoff (harmonics ``-N..N``).
    Returns ``(R, T)`` with ``R[m + N]`` the reflected efficiency of harmonic ``m``.
    """
    harmonics = np.arange(-N, N + 1)
    kx = np.sin(np.radians(theta_deg)) + harmonics * wavelength_over_period
    n = len(kx)
    kx_air = np.sqrt(1.0 - kx ** 2 + 0j)
    kx_sub = np.sqrt(eps_substrate - kx ** 2 + 0j)
    # the matching variable is Hx for s and Ex = (1/eps) Dx for p (see _layer_modes)
    admittance = 1.0 if pol == "s" else eps_substrate
    air = (np.eye(n, dtype=complex), np.diag(kx_air))
    substrate = (np.eye(n, dtype=complex), np.diag(kx_sub / admittance))
    modes = [_layer_modes(layer, kx, harmonics, pol) for layer in layers]
    S = _interface(*air, *(modes[0][:2] if modes else substrate))
    for i, d in enumerate(thicknesses):
        W, V, q = modes[i]
        P = np.diag(np.exp(1j * q * 2.0 * np.pi * d))
        S = _star(S, np.block([[np.zeros((n, n), dtype=complex), P], [P, np.zeros((n, n), dtype=complex)]]))
        below = modes[i + 1][:2] if i + 1 < len(modes) else substrate
        S = _star(S, _interface(W, V, *below))
    a0 = np.zeros(2 * N + 1, dtype=complex)
    a0[N] = 1.0
    n = 2 * N + 1
    reflected = S[:n, :n] @ a0
    transmitted = S[n:, :n] @ a0
    cos_theta = np.cos(np.radians(theta_deg))
    flux_sub = kx_sub.real if pol == "s" else (kx_sub / eps_substrate).real
    return np.abs(reflected) ** 2 * kx_air.real / cos_theta, np.abs(transmitted) ** 2 * flux_sub / cos_theta
