#!/usr/bin/env python3
"""Benchmark the oblique grating model against a rigorous electromagnetic solver.

``optics._oblique`` estimates what a line grating sends to a camera along the
surface normal as ``(sin(pi m d) / (pi m))**2`` times the bare-metal
reflectance: a thin, binary amplitude grating. The owl's lines are buried
aluminium as thick as a visible wavelength, so that estimate is checked here
with rigorous coupled-wave analysis (RCWA), which solves Maxwell's equations in
the layered stack without a thin-grating or scalar approximation.

Everything below is a prediction. Nothing here has been measured on silicon.

The solver
    ``scripts/rcwa1d.py``, a 1D rigorous coupled-wave analysis written for this
    benchmark (Fourier modal method, Redheffer scattering matrices, Li's
    factorisation rules), and the open-source solver ``grcwa`` 0.1.3
    (https://github.com/weiliangjinca/grcwa, GPL-3.0, pinned in ``SOLVER`` from
    its git commit because the PyPI 0.1.2 release has no ``RT_Solve``) as the
    independent cross-check: both are run on every committed case and the
    differences are recorded (``cross_check_grcwa``). The two agree to the
    printed digits for s and p on lossless and metallic gratings; on the full
    owl stacks grcwa's p result drifts with the cutoff (its history is kept as
    ``grcwa_p_history``) because its non-symmetric eigenproblem is ill
    conditioned for the strongly evanescent harmonics of a metal line, while
    ``rcwa1d`` solves the same eigenproblem through its symmetric similar
    form. grcwa is a research dependency: nothing in ``gf180_chip_art`` or in
    the tests imports it, and ``pytest`` runs without it.

    Both take the grating layer's permittivity from the exact Laurent series
    ``eps_gap * delta_m0 + (eps_line - eps_gap) * d * sinc(m d)`` of a line of
    duty ``d``, never from a raster. ``rcwa1d`` runs the two polarisations as
    decoupled 1D problems (``rcwa1d``'s docstring gives the factorisation
    rules and references); grcwa runs its full-vector formulation on a lattice
    of ``p`` along x and ``p / (N + 1)`` along y, whose ``2N + 1`` shortest
    reciprocal vectors are exactly the harmonics of the invariant direction.
    Increasing the cutoff N is the convergence check, and a lossless
    dielectric grating is run as an energy-conservation check (``R + T = 1``).

Run command (from the repository root, with the package installed; grcwa is
optional and only used for the cross-check, ``pip install
git+https://github.com/weiliangjinca/grcwa.git@c52f10a138f4b2d5c897b7670967813c36af8d9b``):

    OPENBLAS_NUM_THREADS=1 python scripts/rcwa_benchmark.py --out optics/grating_rcwa.json

``OPENBLAS_NUM_THREADS=1`` is set by the script before numpy is imported: on a
shared host the threaded BLAS can make a 120 x 120 inversion a thousand times
slower. The script installs nothing and exits non-zero if the control or the
convergence check fails.

Geometry (top to bottom, z along the surface normal; light at 60 degrees off
the normal along +x, lines along y, camera along the normal):

    air                                      semi-infinite, incident medium
    Si3N4   passivation nitride              gf180mcuD 600 nm (ASSUMED), sg13cmos5l 400 nm (nominal)
    SiO2    passivation oxide + overburden  gf180mcuD Metal1 500 + 4350 nm, sg13cmos5l Metal2 1500 + 4910 nm
    Al lines in SiO2                         the process's modelled metal thickness, width ``w`` in period ``p``
    SiO2    interlevel dielectric            gf180mcuD 860 nm, sg13cmos5l 2000 nm
    Si                                       semi-infinite substrate

The stack is ``optics.Stack.surface_films`` for the same reflector, with the
metal opened into its modelled thickness and the oxide below it taken from
``z_top - thickness``. Every dielectric is modelled as fused silica
(Sellmeier), the nitride with Philipp's Sellmeier form, the metal and the
substrate with the tabulated Rakic aluminium and Green silicon of
``materials.py``. The grating is uncovered, infinite and periodic: die fill,
straps and artwork edges are out of scope.

Efficiencies are relative to the incident power, per order. Order ``m`` is
evaluated at its normal-exit wavelength ``p * sin(60 deg) * 1000 / m`` nm,
where the grating equation sends it along the normal; in the solver's sign
convention (in-plane wavevector of the incident light along +x) that is
harmonic ``-m``. Only wavelengths inside the model's 380-780 nm band are run.

Absorption sign convention: both solvers use ``exp(-i omega t)``, so a
passive medium has ``Im(eps) > 0`` and takes ``n + ik`` with ``k > 0``.
``optics`` writes the same media as ``n - ik``; the benchmark conjugates the
tabulated indices for the solvers, and the control records both signs'
residuals against ``optics.reflectance`` (the wrong one is off by up to 0.5
in reflectance, the right one by 1e-15).

The simple model's number for order ``m`` is the height of its Gaussian at
the centre wavelength, ``(sin(pi m d) / (pi m))**2 * |(n - 1) / (n + 1)|**2``
with the on-grid duty and the tabulated aluminium index interpolated at the
wavelength. That is what ``optics._oblique`` adds to the spectrum, before its
NA term (a Gaussian of unit height: it widens the peak and never rescales
it), the preview's visible-area weight, and any exposure or display mapping.
The RCWA number is the power of the one plane wave that order sends along
the normal, so both are compared at zero camera NA and full area.

Brightness is ranked on one basis for both models: the photopic weight
``sum_m S(lam_m) ybar(lam_m) eta_m`` over the in-band orders, with the
preview's 5600 K Planck source ``optics.illuminant`` and the ``y`` bar of
``optics.cmf``, before exposure or display mapping. The RCWA value is
reported for s and p input polarisation and for unpolarised light (their
mean); the simple model has no polarisation. A difference within the
convergence tolerance propagated through the weights is reported as a tie.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import math
import os
import platform
import sys
import time
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # before numpy is imported

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rcwa1d  # noqa: E402
from gf180_chip_art import optics  # noqa: E402
from gf180_chip_art.materials import MATERIALS  # noqa: E402
from gf180_chip_art.patterns import Grating  # noqa: E402
from gf180_chip_art.process import Process  # noqa: E402

SOLVER = {
    "name": "grcwa", "primary": "scripts/rcwa1d.py (1D RCWA, this repository)",
    "version": "0.1.3",
    "source": "git+https://github.com/weiliangjinca/grcwa.git@c52f10a138f4b2d5c897b7670967813c36af8d9b",
    "license": "GPL-3.0",
    "role": "independent cross-check of scripts/rcwa1d.py (the benchmark solver)",
}
RUN_COMMAND = "OPENBLAS_NUM_THREADS=1 python scripts/rcwa_benchmark.py --out optics/grating_rcwa.json"

ELEVATION_DEG = 60.0
AZIMUTH_DEG = 0.0
BAND_NM = (380.0, 780.0)
ORDERS = (1, 2, 3)
SWEEP_DUTY = (0.3, 0.4, 0.5, 0.6)
LADDER = (3, 5, 8, 12, 16, 24, 32, 48, 64, 96, 128, 160, 200)
SWEEP_CUTOFF = 160
GRCWA_HISTORY = (16, 32, 64)
CROSS_CHECK_CUTOFF = 64
CONTROL_WAVELENGTHS_NM = (380.0, 450.0, 500.0, 550.0, 600.0, 650.0, 700.0, 780.0)
CONTROL_CUTOFF = 32  # a uniform structure is exact at any cutoff
CONTROL_TOLERANCE = 1e-6  # absolute reflectance residual
CONVERGENCE_TOLERANCE = 1e-4  # absolute change in an order efficiency at the final refinement
ILLUMINANT_KELVIN = 5600.0  # the preview's

INKS = {"#2ee8f3": "cyan", "#efa242": "orange", "#ff4a30": "eyes"}
CASES = (  # (process, build report, spec, grating layer)
    ("gf180mcuD", "art/owl/build/gf180_chip_art__owl_140.json", "art/owl/owl.yaml", "Metal1"),
    ("sg13cmos5l", "art/owl/build/sg13cmos5l_owl.json", "art/owl/sg13cmos5l.yaml", "Metal2"),
)

POLS = {"s": (0.0, 1.0), "p": (1.0, 0.0)}  # grcwa (p_amp, s_amp); s has E along the lines


# -- inputs from the committed build reports ------------------------------------
def committed_cases():
    """The owl's cyan, orange and eyes strokes per process, as built."""
    import yaml

    out = []
    for process, report, spec, layer in CASES:
        proc = Process.load(process)
        inks = {ink["name"]: ink for ink in yaml.safe_load((ROOT / spec).read_text(encoding="utf-8"))["inks"]}
        for entry in json.loads((ROOT / report).read_text(encoding="utf-8"))["grating_tuning"]:
            if entry.get("angle") != 90:
                continue
            pattern = inks[INKS[entry["colour"]]]["layers"][layer]["grating"]
            pitch, line = Grating(entry["pitch_um"], pattern["angle"], pattern["duty"]).actual(proc.layer(layer))
            out.append({
                "id": f"{process}-{INKS[entry['colour']]}",
                "process": process,
                "ink": INKS[entry["colour"]],
                "layer": layer,
                "build": report,
                "spec": spec,
                "tuning_pitch_um": entry["pitch_um"],
                "tuning_order": entry["order"],
                "spec_duty": pattern["duty"],
                "pitch_um": pitch,
                "line_um": line,
                "stack": stack_nm(proc, layer),
            })
    return out


def stack_nm(proc, layer):
    """``optics.Stack.surface_films`` for ``layer`` with the metal opened into
    its modelled thickness: films from the surface down, in nm."""
    lay = proc.layer(layer)
    ox, nit = proc.passivation_nm
    return {
        "nitride_nm": nit,
        "oxide_over_grating_nm": ox + (proc.surface_z_um - lay.z_top) * 1000.0,
        "metal_nm": lay.thickness * 1000.0,
        "oxide_under_grating_nm": (lay.z_top - lay.thickness) * 1000.0,
        "passivation_oxide_nm": ox,
        "passivation_source": "assumed" if proc.name == "gf180mcuD" else "nominal",
        "substrate": proc.substrate,
        "material": lay.material,
    }


def films_um(stack):
    """The uniform films of ``stack`` (metal filled) for the solver, and the
    same as ``optics.reflectance`` films: [(thickness_nm, material)]."""
    return ([(stack["nitride_nm"], "Si3N4"), (stack["oxide_over_grating_nm"], "SiO2"),
             (stack["metal_nm"], "Al"), (stack["oxide_under_grating_nm"], "SiO2")], stack["substrate"])


# -- optical constants ----------------------------------------------------------
def eps_at(kind, wl_nm, sign=+1):
    """Permittivity at ``wl_nm``; ``sign`` is +1 for ``n + ik``, -1 for ``n - ik``."""
    wl = np.asarray(wl_nm, dtype=float)
    if kind == "SiO2":
        n = optics.n_sio2(wl).astype(complex)
    elif kind == "Si3N4":
        n = optics.n_si3n4(wl).astype(complex)
    else:
        tab = MATERIALS[kind](wl)
        n = tab.real + 1j * sign * np.abs(tab.imag)
    return n ** 2


OPTICAL_INDEX = {"SiO2": optics.n_sio2, "Si3N4": optics.n_si3n4, **MATERIALS}


# -- the solver ----------------------------------------------------------------
def solve(layers, pitch_um, wl_nm, pol, N, incidence_deg=ELEVATION_DEG):
    """Diffraction efficiencies by harmonic of light ``wl_nm`` on ``layers``.

    ``layers`` is a list of ``(thickness_um, eps)`` for uniform layers or
    ``(thickness_um, (eps_line, eps_gap, duty))`` for a grating layer, top
    first, then ``(None, eps_substrate)``. The semi-infinite top medium is
    air. Returns ``(by_order, R_total, T_total)`` with ``by_order[m]`` the
    reflected efficiency of harmonic ``m`` relative to the incident power.
    """
    lam = wl_nm / 1000.0
    stack = [("grating", *eps) if isinstance(eps, tuple) else ("uniform", eps) for _, eps in layers[:-1]]
    R, T = rcwa1d.solve(stack, [d / lam for d, _ in layers[:-1]], lam / pitch_um, incidence_deg, pol,
                        layers[-1][1], N)
    return {m - N: float(r) for m, r in enumerate(R)}, float(np.sum(R)), float(np.sum(T))


try:
    import grcwa  # the cross-check solver; optional
    GRCWA_VERSION = importlib.metadata.version("grcwa")
except ImportError:  # pragma: no cover - the benchmark runs, the cross-check is skipped
    grcwa = None
    GRCWA_VERSION = None


def grcwa_solve(layers, pitch_um, wl_nm, pol, N):
    """grcwa 0.1.3 on the same ``layers``: ``(by_order, R_total, T_total)``."""
    from grcwa import rcwa

    lam = wl_nm / 1000.0
    nG = 2 * N + 2  # grcwa keeps whole shells of equal |G|: this yields 2N + 1
    prb = rcwa.obj(nG=nG, L1=[pitch_um, 0], L2=[0, pitch_um / (N + 1)], freq=1.0 / lam,
                   theta=math.radians(ELEVATION_DEG), phi=math.radians(AZIMUTH_DEG), verbose=0)
    prb.Add_LayerUniform(lam, 1.0)
    gratings = []
    for d, eps in layers[:-1]:
        if isinstance(eps, tuple):
            prb.Add_LayerGrid(d, 2, 1)  # registered as patterned; its matrices are set below
            gratings.append((prb.Layer_N - 1, eps))
        else:
            prb.Add_LayerUniform(d, eps)
    prb.Add_LayerUniform(lam, layers[-1][1])
    prb.Init_Setup()
    harmonics = prb.G[:, 0].astype(int)
    assert (prb.nG == 2 * N + 1 and np.all(prb.G[:, 1] == 0)
            and sorted(harmonics.tolist()) == list(range(-N, N + 1))), "unexpected harmonic set"
    for i, (eps_line, eps_gap, duty) in gratings:
        f = rcwa1d.lamellar_series(eps_line, eps_gap, duty)
        finv = rcwa1d.lamellar_series(1.0 / eps_line, 1.0 / eps_gap, duty)
        t_eps, t_inv = rcwa1d._toeplitz(f, harmonics), rcwa1d._toeplitz(finv, harmonics)
        epinv = np.linalg.inv(t_eps)
        zero = np.zeros_like(t_eps)
        ep2 = np.block([[t_eps, zero], [zero, t_eps]])
        patterned = prb.id_list[i][2]
        prb.Patterned_epinv_list[patterned] = epinv
        prb.Patterned_ep2_list[patterned] = ep2
        kp = rcwa.MakeKPMatrix(prb.omega, 1, epinv, prb.kx, prb.ky)
        prb.kp_list[i] = kp
        prb.q_list[i], prb.phi_list[i] = rcwa.SolveLayerEigensystem(prb.omega, prb.kx, prb.ky, kp, ep2)
    p_amp, s_amp = POLS[pol]
    prb.MakeExcitationPlanewave(p_amp, 0.0, s_amp, 0.0, order=0)
    R, T = prb.RT_Solve(normalize=1, byorder=1)
    return dict(zip(harmonics.tolist(), map(float, R))), float(np.sum(R)), float(np.sum(T))


def control(stack, wl_nm, N):
    """Uniform-metal control at normal incidence on ``stack`` with its metal
    filled: the solver on the same films, constants and wavelength as
    ``optics.reflectance``. Returns a dict of residuals for both signs."""
    thick, substrate = films_um(stack)
    tmm = float(optics.reflectance([(OPTICAL_INDEX[k], d) for d, k in thick], substrate, np.array([wl_nm]))[0])
    out = {"wavelength_nm": wl_nm, "tmm_reflectance": tmm}
    for label, sign in (("s", +1), ("p", +1), ("wrong_sign", -1)):
        layers = [(d / 1000.0, eps_at(k, wl_nm, sign)) for d, k in thick] + [(None, eps_at(substrate, wl_nm, sign))]
        by_order, r, _ = solve(layers, 0.565, wl_nm, label if label != "wrong_sign" else "s", N, incidence_deg=0.0)
        assert abs(r - by_order[0]) < 1e-9, "a uniform structure reflects in the zero order only"
        out[f"rcwa_{label}"] = r
    out["residual"] = max(abs(out["rcwa_s"] - tmm), abs(out["rcwa_p"] - tmm))
    out["residual_wrong_sign"] = abs(out["rcwa_wrong_sign"] - tmm)
    return out


def energy_check(N):
    """A lossless dielectric grating (SiO2 lines in air, 0.8 um pitch, 0.3 um
    thick, over fused silica) at the benchmark's incidence: R + T must be 1."""
    eps = eps_at("SiO2", 550.0)
    out = {}
    for pol in POLS:
        _, r, t = solve([(0.3, (eps, 1.0, 0.5)), (None, eps)], 0.8, 550.0, pol, N)
        out[pol] = {"reflected": r, "transmitted": t, "R_plus_T_minus_1": r + t - 1.0}
    return out


# -- orders, the simple model and brightness ------------------------------------
def exit_wavelength_nm(pitch_um, m):
    return pitch_um * 1000.0 * math.sin(math.radians(ELEVATION_DEG)) * abs(math.cos(math.radians(AZIMUTH_DEG))) / m


def in_band(wl_nm):
    return BAND_NM[0] <= wl_nm <= BAND_NM[1]


def simple_efficiency(line_um, pitch_um, m, wl_nm):
    """The centre height of ``optics._oblique``'s Gaussian for order ``m``."""
    duty = line_um / pitch_um
    metal = MATERIALS["Al"](np.array([wl_nm]))[0]
    return (math.sin(math.pi * m * duty) / (math.pi * m)) ** 2 * float(abs((metal - 1) / (metal + 1)) ** 2)


def weight(wl_nm):
    """Photopic weight ``S * ybar`` of the preview's illuminant and observer at ``wl_nm``."""
    ill = optics.illuminant(optics.WL, ILLUMINANT_KELVIN)
    return float(np.interp(wl_nm, optics.WL, ill * optics.cmf(optics.WL)[:, 1]))


def grating_layers(case, lam):
    """The solver's layers for ``case`` at ``lam`` nm: the stack with the
    grating layer as ``(metal thickness, (eps_Al, eps_SiO2, duty))``."""
    eps = {k: eps_at(k, lam) for k in ("Si3N4", "SiO2", "Al")}
    st = case["stack"]
    return [(st["nitride_nm"] / 1000.0, eps["Si3N4"]),
            (st["oxide_over_grating_nm"] / 1000.0, eps["SiO2"]),
            (st["metal_nm"] / 1000.0, (eps["Al"], eps["SiO2"], case["line_um"] / case["pitch_um"])),
            (st["oxide_under_grating_nm"] / 1000.0, eps["SiO2"]),
            (None, eps_at(st["substrate"], lam))]


def solver_only(case, m, N, pol):
    """The solver's number for order ``m`` of the committed geometry:
    ``(efficiency, R_total, T_total)``."""
    lam = exit_wavelength_nm(case["pitch_um"], m)
    by_order, r, t = solve(grating_layers(case, lam), case["pitch_um"], lam, pol, N)
    return by_order[-m], r, t


def grcwa_only(case, m, N, pol):
    """grcwa's efficiency for order ``m`` of the committed geometry, or None
    when the cross-check solver is not installed."""
    if grcwa is None:
        return None
    lam = exit_wavelength_nm(case["pitch_um"], m)
    return grcwa_solve(grating_layers(case, lam), case["pitch_um"], lam, pol, N)[0][-m]


def evaluate(stack, pitch, line, m, N):
    """Order ``m`` of the grating at its normal-exit wavelength, or why it is omitted."""
    lam = exit_wavelength_nm(pitch, m)
    entry = {"m": m, "wavelength_nm": lam, "in_band": in_band(lam)}
    if not entry["in_band"]:
        side = "below" if lam < BAND_NM[0] else "above"
        entry["omitted_because"] = (f"{lam:.1f} nm is {side} the model's {BAND_NM[0]:.0f}-{BAND_NM[1]:.0f} nm band "
                                    f"(order {m} of a {pitch:.3f} um pitch at {ELEVATION_DEG:.0f} deg)")
        return entry
    entry["simple_efficiency"] = simple_efficiency(line, pitch, m, lam)
    eps = {k: eps_at(k, lam) for k in ("Si3N4", "SiO2", "Al")}
    layers = [(stack["nitride_nm"] / 1000.0, eps["Si3N4"]),
              (stack["oxide_over_grating_nm"] / 1000.0, eps["SiO2"]),
              (stack["metal_nm"] / 1000.0, (eps["Al"], eps["SiO2"], line / pitch)),
              (stack["oxide_under_grating_nm"] / 1000.0, eps["SiO2"]),
              (None, eps_at(stack["substrate"], lam))]
    entry["rcwa"] = {}
    for pol in POLS:
        by_order, r, t = solve(layers, pitch, lam, pol, N)
        entry["rcwa"][pol] = {"efficiency": by_order[-m], "reflected_total": r,
                              "transmitted_into_substrate": t, "absorbed": 1.0 - r - t}
    entry["rcwa"]["unpolarised"] = {"efficiency": (entry["rcwa"]["s"]["efficiency"] + entry["rcwa"]["p"]["efficiency"]) / 2.0}
    entry["efficiency_difference"] = {pol: entry["rcwa"][pol]["efficiency"] - entry["simple_efficiency"] for pol in POLS}
    entry["efficiency_difference"]["unpolarised"] = entry["rcwa"]["unpolarised"]["efficiency"] - entry["simple_efficiency"]
    return entry


def sweep_geometry(proc, layer, pitch, committed_line, duty):
    """``Grating._ortho``'s on-grid line for ``duty`` and what it violates."""
    lay = proc.layer(layer)
    w = max(proc.snap_up(lay.min_width), proc.snap(pitch * duty))
    violations = []
    if w < proc.snap_up(lay.min_width):
        violations.append("min_width")
    if pitch - w * proc.dbu_um < proc.snap_up(lay.min_space) * proc.dbu_um:
        violations.append("min_space")
    return {
        "duty_nominal": duty,
        "line_um": w * proc.dbu_um,
        "duty": w * proc.dbu_um / pitch,
        "is_committed_geometry": abs(w * proc.dbu_um - committed_line) < 1e-9,
        "width_clamped_to_min_width": w == proc.snap_up(lay.min_width) > proc.snap(pitch * duty),
        "rule_violation": violations or None,
    }


def brightness_report(cases, tolerance):
    """Rank cyan, orange and eyes per process and model on the common basis."""
    def photopic(case, key):
        if key == "simple":
            return sum(weight(o["wavelength_nm"]) * o["simple_efficiency"] for o in case["orders"] if o["in_band"])
        return sum(weight(o["wavelength_nm"]) * o["rcwa"][key]["efficiency"] for o in case["orders"] if o["in_band"])

    report = {}
    for process in dict.fromkeys(c["process"] for c in cases):
        mine = [c for c in cases if c["process"] == process]
        in_band = [o for c in mine for o in c["orders"] if o["in_band"]]
        tie_tol = sum(weight(o["wavelength_nm"]) for o in in_band) * tolerance / len(mine)
        entry = {}
        for key in ("simple", "s", "p", "unpolarised"):
            vals = {c["ink"]: photopic(c, key) for c in mine}
            ordered = sorted(vals, key=lambda k: -vals[k])
            entry[key] = {"values": vals, "ranking": ordered,
                          "ties": sorted([sorted((a, b)) for i, a in enumerate(ordered) for b in ordered[i + 1:]
                                          if abs(vals[a] - vals[b]) <= 2 * tie_tol]),
                          "tie_tolerance": tie_tol}
        report[process] = entry
    return report


# -- the benchmark -------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="optics/grating_rcwa.json")
    ap.add_argument("--ladder", default=",".join(map(str, LADDER)))
    ap.add_argument("--sweep-cutoff", type=int, default=SWEEP_CUTOFF)
    ap.add_argument("--cases", default="", help="comma-separated case ids to run (default: all)")
    args = ap.parse_args(argv)

    t_start = time.time()
    ladder = [int(v) for v in args.ladder.split(",")]
    cases = committed_cases()
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [c for c in cases if c["id"] in wanted]

    # validation 1: the uniform-metal control, both stacks, both signs
    controls = []
    for process in dict.fromkeys(c["process"] for c in cases):
        stack = next(c["stack"] for c in cases if c["process"] == process)
        for wl in CONTROL_WAVELENGTHS_NM:
            controls.append({"process": process, **control(stack, wl, CONTROL_CUTOFF)})
    control_max = max(c["residual"] for c in controls)
    energy = energy_check(CONTROL_CUTOFF)
    print(f"control: max residual {control_max:.2e}; energy |R+T-1| max "
          f"{max(abs(e['R_plus_T_minus_1']) for e in energy.values()):.2e}", file=sys.stderr)

    # validation 2: the convergence ladder; the final run is the reported one
    for case in cases:
        proc = Process.load(case["process"])
        runs = []
        for N in ladder:
            runs.append((N, [evaluate(case["stack"], case["pitch_um"], case["line_um"], m, N) for m in ORDERS]))
            print(f"{case['id']}: N={N} " + " ".join(f"m{o['m']}={o['rcwa']['s']['efficiency']:.6f}/"
                                                     f"{o['rcwa']['p']['efficiency']:.6f}" for o in runs[-1][1] if o["in_band"]),
                  file=sys.stderr)
        final_N, case["orders"] = runs[-1]
        for order in case["orders"]:
            if not order["in_band"]:
                continue
            hist = {pol: [next(o for o in orders if o["m"] == order["m"])["rcwa"][pol]["efficiency"] for _, orders in runs]
                    for pol in POLS}
            order["grcwa_p_history"] = [
                {"N": Ln, "efficiency": grcwa_only(case, order["m"], Ln, "p")} for Ln in GRCWA_HISTORY]
            order["cross_check_grcwa"] = {pol: {"rcwa1d": solver_only(case, order["m"], CROSS_CHECK_CUTOFF, pol)[0],
                                                "grcwa": grcwa_only(case, order["m"], CROSS_CHECK_CUTOFF, pol)}
                                          for pol in POLS}
            order["convergence"] = {pol: {"efficiencies": hist[pol],
                                          "final_change": abs(hist[pol][-1] - hist[pol][-2]),
                                          "final_change_relative": abs(hist[pol][-1] - hist[pol][-2]) / max(abs(hist[pol][-1]), 1e-12)}
                                    for pol in POLS}
        case["sweep"] = []
        for duty in SWEEP_DUTY:
            geom = sweep_geometry(proc, case["layer"], case["pitch_um"], case["line_um"], duty)
            geom["orders"] = [evaluate(case["stack"], case["pitch_um"], geom["line_um"], m, args.sweep_cutoff) for m in ORDERS]
            case["sweep"].append(geom)
        print(f"{case['id']}: sweep done at {time.time() - t_start:.0f}s", file=sys.stderr)

    converged = all(o["convergence"][pol]["final_change"] <= CONVERGENCE_TOLERANCE
                    for c in cases for o in c["orders"] if o["in_band"] for pol in POLS)
    passive = all(o["rcwa"][pol]["absorbed"] >= -1e-9 for c in cases for o in c["orders"] if o["in_band"] for pol in POLS)
    out = {
        "schema": 1,
        "generated_by": "scripts/rcwa_benchmark.py",
        "run_command": RUN_COMMAND,
        "solver": {**SOLVER, "python": platform.python_version(), "numpy": np.__version__,
                   "grcwa_installed": GRCWA_VERSION},
        "conventions": {
            "elevation_deg": ELEVATION_DEG, "azimuth_deg": AZIMUTH_DEG, "band_nm": list(BAND_NM),
            "orders": list(ORDERS), "ladder": ladder, "sweep_cutoff": args.sweep_cutoff,
            "grating_matrices": "exact Laurent series of the lamellar grating; s eigenproblem Kx^2 - [eps]; "
                                "p eigenproblem [eps]^-1 (Kx [eps]^-1 Kx - I) with [1/eps] admittance",
            "absorption_sign": "both solvers use exp(-i omega t): passive media take n + ik (Im(eps) > 0); optics writes n - ik",
            "efficiency": "power in the order relative to incident power, at its normal-exit wavelength, zero camera NA",
            "simple_model": "peak height of optics._oblique's Gaussian per order: (sin(pi m d)/(pi m))^2 * |(n-1)/(n+1)|^2 "
                            "with the on-grid duty; NA term, visible-area weight and exposure mapping excluded",
            "brightness": f"sum over in-band orders of S(lam) ybar(lam) eta(lam); S = optics.illuminant at {ILLUMINANT_KELVIN:.0f} K, "
                          "ybar = optics.cmf; before exposure or display mapping; a difference within the tie tolerance is a tie",
            "units": "um for lengths, nm for wavelengths",
        },
        "optical_constants": {
            "SiO2": "Sellmeier fused silica (optics.n_sio2)", "Si3N4": "Sellmeier (optics.n_si3n4)",
            "Al": "Rakic table, materials._AL, linear interpolation", "Si": "Green table, materials._SI",
            "dielectrics": "every oxide and nitride film is modelled as one of the two Sellmeier glasses",
        },
        "tolerances": {"control_reflectance_abs": CONTROL_TOLERANCE, "order_efficiency_abs": CONVERGENCE_TOLERANCE},
        "control": {"stack": "air / the case's films with the grating layer filled with metal / Si, normal incidence, both polarisations",
                    "runs": controls, "max_residual": control_max, "pass": control_max <= CONTROL_TOLERANCE},
        "cases": cases,
        "brightness": brightness_report(cases, CONVERGENCE_TOLERANCE),
        "converged": converged,
        "cross_check_max_abs_difference": max((abs(o["cross_check_grcwa"][pol]["rcwa1d"] - o["cross_check_grcwa"][pol]["grcwa"])
                                               for c in cases for o in c["orders"] if o["in_band"] for pol in POLS
                                               if o["cross_check_grcwa"][pol]["grcwa"] is not None), default=None),
        "energy_conservation_passive": passive,
        "energy_check": {"structure": "air / SiO2 lines (duty 0.5) in air, 0.3 um, 0.8 um pitch / SiO2, 550 nm, 60 deg",
                         "cutoff": CONTROL_CUTOFF, "results": energy},
        "runtime_s": round(time.time() - t_start, 1),
    }
    path = ROOT / args.out
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: control {control_max:.2e} ({'pass' if out['control']['pass'] else 'FAIL'}), "
          f"converged={converged}, passive={passive}, {out['runtime_s']}s", file=sys.stderr)
    return 0 if (out["control"]["pass"] and converged and passive) else 1


if __name__ == "__main__":
    sys.exit(main())
