"""A process as data: what the generator needs to know about one
manufacturing process, passed through the pipeline as a :class:`Process`.

A process holds the database unit and manufacturing grid, the edge angles a
polygon may have, the slotting and wide-metal rules, the boundary and
fill-exclusion layers written around a macro, the metals with their rules,
heights and material, and the planarised surface the optical model stacks its
assumed passivation on. No pipeline module keeps a process fact of its own:
every one of them is read from the object the caller passes in. A build may
forbid some of a process's layers (``Process.forbidden``): a shuttle's
allowlist or the integrating design may keep them for itself.

The default fill exclusion is one or more GDS layers. A metal may also
declare a ``nofill`` purpose selectable by a build as ``<metal>.nofill``.

A description is a YAML file; ``processes/gf180mcuD.yaml`` is the first
instance. :meth:`Process.load` takes a process by name, one shipped in the
package, or by the path of a description outside it, so a process this
repository cannot publish can supply its own data. Geometry and stack values
are required. A description may also supply nominal oxide and nitride
passivation thicknesses for previews, and one more film above the nitride
(``top_film``, such as a polyimide) with its thickness and index.

A rule a process does not have is written ``none`` (:data:`NO_RULE`), and held
as ``None``: ``max_unslotted_um`` (no slots), ``wide_um`` with every layer's
``wide_space`` and ``wide_rule`` (no wide-metal spacing) and ``min_area``. The
key is still required, and no other key accepts it. A layer's ``wide_space``
and ``wide_rule`` are ``none`` together, and a layer with a wide rule needs the
process's ``wide_um``; a ``wide_um`` that no layer uses is allowed and does
nothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from importlib.resources import files
from pathlib import Path

import yaml

from .materials import MATERIALS

PACKAGE = "gf180_chip_art"
DESCRIPTIONS = "processes"  # the package directory the shipped descriptions live in
DEFAULT_PROCESS = "gf180mcuD"
ASSUMED_PASSIVATION_NM = (500.0, 600.0)  # historical preview assumption
FILL_EXCLUSION = "fill_exclusion"  # how a build names the process's fill-exclusion marker when it forbids it
NO_RULE = "none"  # how a description says a rule does not exist

PROCESS_KEYS = ("name", "dbu_um", "grid_um", "legal_angles", "max_unslotted_um", "wide_um",
                "pr_boundary", "fill_exclusion", "surface_z_um", "substrate", "layers")
LAYER_KEYS = ("gds", "min_width", "min_space", "wide_space", "wide_rule", "min_area", "z_top", "thickness",
              "material", "display_name")

# How a deck finds the metal that needs wide_space (legalize.violations):
#   square    the edges of the part of a polygon that holds an axis-aligned
#             wide_um x wide_um square (gf180mcu metal.rb M#.2b)
#   isotropic the edges of the part that survives erosion by wide_um / 2 on
#             every side (sky130A mN.3ab; IHP M#.f, without its parallel run)
#   polygon   every edge of a polygon none of whose edges is wide_um long or
#             shorter, and nothing of any other polygon (gf180mcu MT.2b)
WIDE_RULES = ("square", "isotropic", "polygon")


@dataclass(frozen=True)
class Film:
    """A dielectric film above the passivation nitride: its thickness in nm
    and its real, non-dispersive refractive index."""

    thickness_nm: float
    index: float

    def __post_init__(self):
        for name, low, kind in (("thickness_nm", 0.0, "a number from 0 up"), ("index", 1.0, "a number from 1 up")):
            value = getattr(self, name)
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                    or value < low):
                raise ValueError(f"'top_film': {name!r} must be {kind}, not {value!r}")
            object.__setattr__(self, name, float(value))

    @staticmethod
    def from_dict(raw, source: str) -> "Film":
        """The film a ``top_film`` mapping describes, as a description and a
        build report both write it."""
        _check_keys(raw, ("thickness_nm", "index"), f"{source}: 'top_film'")
        try:
            return Film(raw["thickness_nm"], raw["index"])
        except ValueError as err:
            raise ValueError(f"{source}: {err}") from None

    def as_dict(self) -> dict:
        return {"thickness_nm": self.thickness_nm, "index": self.index}


@dataclass(frozen=True)
class Layer:
    """One metal of a process: its GDSII layer, the rules the legaliser keeps,
    and what it is made of and where its top surface sits (um), for the optics
    model. ``Process.layer`` hands a layer out bound to its process, so every
    grid and rule question is answered through ``lay.process``; the records a
    process holds are unbound."""

    name: str
    gds: tuple[int, int]
    min_width: float  # um
    min_space: float  # um
    wide_space: float | None  # um, spacing to a wide (over wide_um x wide_um) feature; None = no rule
    wide_rule: str | None  # one of WIDE_RULES: how the deck finds the wide metal; None = no rule
    min_area: float | None  # um^2; None = no rule
    z_top: float  # z of the layer's top surface, um
    thickness: float  # um
    material: str  # what it looks like from above: the reflector at its top surface
    display_name: str  # short name used in mixed swatch labels
    process: "Process | None" = field(default=None, compare=False, hash=False, repr=False)
    nofill: tuple[int, int] | None = None  # optional per-metal dummy-fill exclusion

    @property
    def separation(self) -> float:
        """um between slots' edges and between differently patterned pixels:
        the wide-metal spacing, or ``min_space`` where there is no wide rule."""
        return self.min_space if self.wide_space is None else self.wide_space

    @property
    def min_area_um2(self) -> float:
        """The smallest area a shape may have: 0 where there is no rule."""
        return 0.0 if self.min_area is None else self.min_area


@dataclass(frozen=True)
class Process:
    name: str
    dbu_um: float  # the design database unit the rules are written against
    grid_um: float  # every vertex lands on this grid
    legal_angles: tuple[int, ...]  # edge directions a polygon may have, degrees in [0, 180)
    max_unslotted_um: float | None  # no metal may contain a square of this side without slots; None = no rule
    wide_um: float | None  # a feature is wide when its length and width exceed this; None = no rule
    pr_boundary: tuple[int, int]  # the boundary layer written around a macro
    fill_exclusion: tuple[tuple[int, int], ...]  # the layers that keep the flow's dummy fill out of a macro
    surface_z_um: float  # the planarised dielectric surface under the passivation
    substrate: str  # what is under the field oxide (an optics material)
    layers: dict[str, Layer]  # bottom to top; the last is the top metal
    # Optical assumption for descriptions predating nominal passivation data.
    passivation_nm: tuple[float, float] = ASSUMED_PASSIVATION_NM
    top_film: Film | None = None  # a film above the nitride
    grid_dbu: int = field(init=False)  # the grid in database units

    def __post_init__(self):
        if not self.layers:
            raise ValueError(f"{self.name}: a process has at least one layer")
        for name, lay in self.layers.items():
            if lay.name != name:
                raise ValueError(f"{self.name}: the layer keyed {name!r} is named {lay.name!r} inside")
        object.__setattr__(self, "layers", dict(self.layers))
        ratio = self.grid_um / self.dbu_um
        if not math.isfinite(ratio) or ratio < 1 or abs(ratio - round(ratio)) > 1e-9 * ratio:
            raise ValueError(f"{self.name}: grid_um {self.grid_um} is not a whole multiple of "
                             f"dbu_um {self.dbu_um}")
        object.__setattr__(self, "grid_dbu", int(round(ratio)))
        object.__setattr__(self, "legal_angles", tuple(self.legal_angles))
        object.__setattr__(self, "pr_boundary", tuple(self.pr_boundary))
        if not self.fill_exclusion:
            raise ValueError(f"{self.name}: fill_exclusion names at least one [layer, datatype]")
        object.__setattr__(self, "fill_exclusion", tuple(tuple(pair) for pair in self.fill_exclusion))
        mappings = [("pr_boundary", self.pr_boundary), *(("fill_exclusion", pair) for pair in self.fill_exclusion)]
        mappings.extend((f"layer {name!r} gds", lay.gds) for name, lay in self.layers.items())
        mappings.extend(self.nofill_layers.items())
        used = {}
        for field_name, mapping in mappings:
            pair = _pair(self.name, field_name, mapping)
            if pair in used:
                raise ValueError(f"{self.name}: {field_name} and {used[pair]} share GDS mapping {pair}")
            used[pair] = field_name
        _material(self.name, "substrate", self.substrate)
        if not self.legal_angles:
            raise ValueError(f"{self.name}: legal_angles is empty")
        for angle in self.legal_angles:
            if not 0 <= angle < 180:
                raise ValueError(f"{self.name}: legal angle {angle} is not in [0, 180)")
        for name, lay in self.layers.items():
            _material(f"{self.name}: layer {name!r}", "material", lay.material)
            if (lay.wide_space is None) != (lay.wide_rule is None):
                raise ValueError(f"{self.name}: layer {name!r}: 'wide_space' and 'wide_rule' are "
                                 f"{NO_RULE!r} together or not at all")
            if lay.wide_rule is not None and self.wide_um is None:
                raise ValueError(f"{self.name}: layer {name!r} has a 'wide_rule' but 'wide_um' is {NO_RULE!r}")
            if name != self.top and lay.z_top >= self.surface_z_um:
                raise ValueError(f"{self.name}: layer {name} is at or above surface_z_um "
                                 f"{self.surface_z_um}, so it is not buried under the surface")

    @property
    def top(self) -> str:
        """The top metal: the layer the passivation covers directly."""
        return next(reversed(self.layers))

    @property
    def top_down(self) -> tuple[str, ...]:
        """Layer names from the top metal down."""
        return tuple(reversed(self.layers))

    def layer(self, name: str) -> Layer:
        """The layer ``name``, bound to this process."""
        try:
            return replace(self.layers[name], process=self)
        except KeyError:
            raise KeyError(f"{self.name} has no layer {name!r}; layers: {', '.join(self.layers)}") from None

    @property
    def nofill_layers(self) -> dict[str, tuple[int, int]]:
        """Per-metal alternatives to the default fill exclusion, by build-spec name."""
        return {f"{name}.nofill": lay.nofill for name, lay in self.layers.items() if lay.nofill is not None}

    def fill_markers(self, nofill=None, forbid=()) -> tuple[tuple[int, int], ...]:
        """The markers to draw for this build's selection and forbidden layers."""
        if nofill is None:
            return () if FILL_EXCLUSION in forbid else self.fill_exclusion
        if not isinstance(nofill, (list, tuple)) or not nofill:
            raise ValueError(f"{self.name}: 'nofill' must be a non-empty list of marker names, got {nofill!r}")
        available = self.nofill_layers
        for name in nofill:
            if not isinstance(name, str) or name not in available:
                raise ValueError(f"{self.name}: unknown nofill marker {name!r}")
        if FILL_EXCLUSION in forbid:
            raise ValueError(f"{self.name}: cannot select nofill markers and forbid {FILL_EXCLUSION!r}")
        if len(set(nofill)) != len(nofill):
            raise ValueError(f"{self.name}: repeated marker in nofill selection {nofill!r}")
        return tuple(available[name] for name in nofill)

    def forbidden(self, names) -> frozenset[str]:
        """The layers a build may not use, as its ``forbid`` list names them:
        metals of this process and :data:`FILL_EXCLUSION` for its fill-exclusion
        marker. The PR boundary is the macro's outline and is never forbidden."""
        out = set()
        for name in names:
            if name == FILL_EXCLUSION or name in self.layers:
                out.add(name)
            elif name == "pr_boundary":
                raise ValueError(f"{self.name}: the PR boundary is the macro's outline and cannot be forbidden")
            else:
                raise ValueError(f"{self.name} cannot forbid {name!r}: not one of its layers "
                                 f"({', '.join(self.layers)}) or {FILL_EXCLUSION!r}")
        return frozenset(out)

    def snap(self, um: float) -> int:
        """um -> dbu, rounded to the manufacturing grid."""
        return int(round(um / self.grid_um)) * self.grid_dbu

    def snap_up(self, um: float) -> int:
        """um -> dbu, rounded *up* to the grid (for minimum dimensions)."""
        return int(math.ceil(um / self.grid_um - 1e-9)) * self.grid_dbu

    @staticmethod
    def load(ref: str | Path, *, relative_to: Path | None = None) -> "Process":
        """Load an exact shipped name or a file relative to ``relative_to``
        (the current directory by default). A Path or a string starting with
        ``./`` can explicitly select a file whose name matches a shipped name."""
        if isinstance(ref, str) and ref in shipped():
            description = files(PACKAGE).joinpath(DESCRIPTIONS, f"{ref}.yaml")
            return Process.from_dict(yaml.safe_load(description.read_text(encoding="utf-8")),
                                     f"{DESCRIPTIONS}/{ref}.yaml")
        path = Path.cwd() / (relative_to or Path(".")) / ref
        if path.is_file():
            return Process.load_file(path)
        if isinstance(ref, Path):
            raise ValueError(f"no process description at {path}")
        raise ValueError(f"no process description at {path} and no shipped process named {ref!r} "
                         f"(available: {', '.join(shipped())})")

    @staticmethod
    def load_file(path: str | Path) -> "Process":
        """The process a description file describes."""
        return Process.from_dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")), str(path))

    @staticmethod
    def from_dict(raw, source: str) -> "Process":
        """The process a loaded description ``raw`` describes; ``source``
        names the description in every error."""
        _check_keys(raw, PROCESS_KEYS, source, optional=("passivation_nm", "top_film"))
        if not isinstance(raw["layers"], dict) or not raw["layers"]:
            raise ValueError(f"{source}: 'layers' must be a mapping of at least one layer, bottom to top")
        films = raw.get("passivation_nm", ASSUMED_PASSIVATION_NM)
        if (not isinstance(films, (list, tuple)) or len(films) != 2
                or any(isinstance(nm, bool) or not isinstance(nm, (int, float)) or not math.isfinite(nm) or nm < 0
                       for nm in films)):
            # Zero is a film the process does not model, as sky130A's nitride.
            raise ValueError(f"{source}: 'passivation_nm' must give [oxide_nm, nitride_nm], each a number from 0 up")
        return Process(
            _text(source, "name", raw["name"]),
            _number(source, "dbu_um", raw["dbu_um"]), _number(source, "grid_um", raw["grid_um"]),
            _angles(source, raw["legal_angles"]),
            _rule(source, "max_unslotted_um", raw["max_unslotted_um"]),
            _rule(source, "wide_um", raw["wide_um"]),
            _pair(source, "pr_boundary", raw["pr_boundary"]),
            _pairs(source, "fill_exclusion", raw["fill_exclusion"]),
            _number(source, "surface_z_um", raw["surface_z_um"], positive=False),
            _text(source, "substrate", raw["substrate"]),
            {name: _layer(name, rec) for name, rec in raw["layers"].items()},
            tuple(float(nm) for nm in films),
            Film.from_dict(raw["top_film"], source) if "top_film" in raw else None)


# -- reading a description ------------------------------------------------------
def _check_keys(mapping, required: tuple[str, ...], where: str, optional: tuple[str, ...] = ()) -> None:
    if not isinstance(mapping, dict):
        raise ValueError(f"{where} must be a mapping, not {type(mapping).__name__}")
    missing = [key for key in required if mapping.get(key) is None]
    if missing:
        raise ValueError(f"{where} is missing {', '.join(repr(key) for key in missing)}")
    unknown = [key for key in mapping if key not in required + optional]
    if unknown:
        raise ValueError(f"{where} has unknown {', '.join(repr(key) for key in unknown)}; "
                         f"a description holds {', '.join(required + optional)}")


def _number(where: str, key: str, value, positive: bool = True) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
            or (positive and value <= 0)):
        kind = "a positive number" if positive else "a number"
        raise ValueError(f"{where}: {key!r} must be {kind}, not {value!r}")
    return float(value)


def _rule(where: str, key: str, value) -> float | None:
    """A rule value: a positive number, or None for :data:`NO_RULE`."""
    if value == NO_RULE:
        return None
    if isinstance(value, str):
        raise ValueError(f"{where}: {key!r} must be a positive number or {NO_RULE!r}, not {value!r}")
    return _number(where, key, value)


def _pair(where: str, key: str, value) -> tuple[int, int]:
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or not all(type(v) is int and 0 <= v <= 65535 for v in value)):
        raise ValueError(f"{where}: {key!r} must be [layer, datatype] with integers in [0, 65535], "
                         f"not {value!r}")
    return (value[0], value[1])


def _pairs(where: str, key: str, value) -> tuple[tuple[int, int], ...]:
    """One or more ``[layer, datatype]`` pairs, as ``fill_exclusion`` gives them."""
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{where}: {key!r} must be a list of [layer, datatype] pairs, not {value!r}")
    return tuple(_pair(where, key, pair) for pair in value)


def _material(where: str, key: str, value: str) -> None:
    if value not in MATERIALS:
        raise ValueError(f"{where}: unsupported {key} {value!r} (available: {', '.join(MATERIALS)})")


def _text(where: str, key: str, value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: {key!r} must be a non-empty string, not {value!r}")
    return value


def _angles(where: str, value) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError(f"{where}: 'legal_angles' must be a list of angles in [0, 180), not {value!r}")
    for angle in value:
        if isinstance(angle, bool) or not isinstance(angle, int) or not 0 <= angle < 180:
            raise ValueError(f"{where}: 'legal_angles' holds {angle!r}, not an angle in [0, 180)")
    if len(set(value)) != len(value):
        raise ValueError(f"{where}: 'legal_angles' repeats an angle: {value!r}")
    return tuple(value)


def _layer(name: str, rec) -> Layer:
    where = f"layer {name!r}"
    _check_keys(rec, LAYER_KEYS, where, optional=("nofill",))
    return Layer(
        name, _pair(where, "gds", rec["gds"]),
        _number(where, "min_width", rec["min_width"]), _number(where, "min_space", rec["min_space"]),
        _rule(where, "wide_space", rec["wide_space"]), _wide_rule(where, rec["wide_rule"]),
        _rule(where, "min_area", rec["min_area"]),
        _number(where, "z_top", rec["z_top"], positive=False),
        _number(where, "thickness", rec["thickness"]), _text(where, "material", rec["material"]),
        _text(where, "display_name", rec["display_name"]),
        nofill=_pair(where, "nofill", rec["nofill"]) if "nofill" in rec else None)


def _wide_rule(where: str, value) -> str | None:
    if value == NO_RULE:
        return None
    if value not in WIDE_RULES:
        raise ValueError(f"{where}: 'wide_rule' must be one of {', '.join(WIDE_RULES)} or {NO_RULE!r}, not {value!r}")
    return value


def shipped() -> list[str]:
    """The names of the descriptions shipped in the package."""
    return sorted(p.name[:-len(".yaml")] for p in files(PACKAGE).joinpath(DESCRIPTIONS).iterdir()
                  if p.name.endswith(".yaml"))
