"""Patterns: what one layer does inside one ink's region.

A pattern turns a clip region (the pixels an ink owns on a layer, already
pulled back from its neighbours) into legal shapes. Three families, one per
optical mechanism:

* ``Solid``    - the layer is fully present. Colour comes from the thin-film
                 stack above whichever reflector is on top (interference).
* ``Halftone`` - a dot or hole screen at a chosen coverage. Changes how much
                 light the layer reflects (tone), and lets the layer below
                 show through.
* ``Grating``  - parallel lines at a pitch near the wavelength of light.
                 Colour comes from diffraction and changes with viewing angle.

Every pattern is anchored to the global origin, never to the region, so two
neighbouring pixels with the same pattern continue it seamlessly and a pattern
looks the same wherever it is placed. Every vertex lands on the process's
grid and every edge is at an angle the process allows.

A pattern keeps no process fact of its own: it takes the layer it is drawn
on, handed out bound to its process by ``Process.layer``, and reads the grid
and the legal angles from there (``lay.process``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import klayout.db as db

from .process import Layer

# The edge angles the renderer draws: the two axes and the two diagonals. A
# process may allow fewer (``legal_angles``); it cannot get more from here.
DRAWABLE_ANGLES = (0, 45, 90, 135)


class Pattern:
    """Base class. Subclasses are frozen dataclasses so they hash: the
    legalizer groups pixels by (layer, pattern)."""

    def render(self, clip: db.Region, lay: Layer) -> db.Region:  # pragma: no cover
        raise NotImplementedError

    def coverage(self, lay: Layer) -> float:
        """Fraction of the area covered, as realised on the grid."""
        raise NotImplementedError  # pragma: no cover

    def describe(self, lay: Layer) -> str:  # pragma: no cover
        return type(self).__name__


@dataclass(frozen=True)
class Solid(Pattern):
    def render(self, clip, lay):
        return clip.dup()

    def coverage(self, lay):
        return 1.0

    def describe(self, lay):
        return "solid"


@dataclass(frozen=True)
class Halftone(Pattern):
    """A square screen with ``cell_um`` period at ``level`` coverage.

    Low coverage draws square dots; high coverage draws square holes in a
    solid sheet. Each is sized to the grid and clamped to the layer's minimum
    width and spacing, so the coverage actually realised is reported by
    :meth:`coverage` and can differ slightly from the requested ``level``.
    """

    level: float
    cell_um: float = 0.0  # 0 = the smallest legal cell for the layer

    def _cell(self, lay):
        proc = lay.process
        if self.cell_um:
            return proc.snap(self.cell_um)
        # Smallest cell that still leaves room for a range of dot sizes.
        return proc.snap_up(2 * (lay.min_width + lay.min_space))

    def _geometry(self, lay):
        """-> (mode, cell, size) with size the dot or hole edge, in dbu."""
        proc = lay.process
        cell = self._cell(lay)
        wmin, smin = proc.snap_up(lay.min_width), proc.snap_up(lay.min_space)
        lvl = min(max(self.level, 0.0), 1.0)
        # Dot: needs size >= wmin, cell - size >= smin.
        dot = int(round(cell * math.sqrt(lvl) / proc.grid_dbu)) * proc.grid_dbu
        if lvl <= 0.5:
            size = max(wmin, min(dot, cell - smin))
            # Area too: a dot must meet the layer's minimum area.
            while (size * proc.dbu_um) ** 2 < lay.min_area_um2 and size < cell - smin:
                size += proc.grid_dbu
            return ("dots", cell, size)
        hole = int(round(cell * math.sqrt(1.0 - lvl) / proc.grid_dbu)) * proc.grid_dbu
        size = max(smin, min(hole, cell - wmin))
        return ("holes", cell, size)

    def coverage(self, lay):
        mode, cell, size = self._geometry(lay)
        frac = (size / cell) ** 2
        return frac if mode == "dots" else 1.0 - frac

    def render(self, clip, lay):
        if self.level <= 0.0:
            return db.Region()
        if self.level >= 1.0:
            return clip.dup()
        mode, cell, size = self._geometry(lay)
        grid = lay.process.grid_dbu
        box = clip.bbox()
        if box.empty():
            return db.Region()
        lattice = db.Region()
        i0, i1 = box.left // cell - 1, box.right // cell + 1
        j0, j1 = box.bottom // cell - 1, box.top // cell + 1
        inset = ((cell - size) // 2) // grid * grid
        for j in range(j0, j1 + 1):
            y = j * cell + inset
            for i in range(i0, i1 + 1):
                x = i * cell + inset
                lattice.insert(db.Box(x, y, x + size, y + size))
        if mode == "dots":
            # Whole dots only: a dot cut by the region edge would be a sliver.
            return lattice.inside(clip)
        # Whole holes only, and only where a full minimum-width rim of metal
        # remains between the hole and the region edge.
        rim = lay.process.snap_up(lay.min_width)
        holes = lattice.inside(clip.sized(-rim))
        return clip - holes

    def describe(self, lay):
        mode, cell, size = self._geometry(lay)
        return (f"halftone {self.coverage(lay):.0%} ({mode} {size * lay.process.dbu_um:.3f} um"
                f" on {cell * lay.process.dbu_um:.3f} um)")


@dataclass(frozen=True)
class Grating(Pattern):
    """Parallel lines: ``pitch_um`` period, ``angle`` in degrees (the
    direction the lines run), ``duty`` the line fraction.

    The angle must be one the process allows an edge at and one the renderer
    draws (``DRAWABLE_ANGLES``); it is checked where the layer is known. For
    45 and 135 degree lines the period is realised on the grid as a multiple
    of two grid steps along x, so the true perpendicular pitch is that over
    sqrt(2); :meth:`actual` reports what was built. Diagonal lines are cut
    into segments with square ends, so no acute corner ever appears where a
    line meets the edge of its region.
    """

    pitch_um: float
    angle: int = 0
    duty: float = 0.5

    def _angle(self, lay) -> int:
        """The angle mod 180, if ``lay``'s process allows an edge at it and
        the renderer draws it."""
        a = self.angle % 180
        if a not in lay.process.legal_angles:
            raise ValueError(f"{lay.name}: grating angle {self.angle} is not a legal edge angle of "
                             f"{lay.process.name} ({', '.join(map(str, lay.process.legal_angles))})")
        if a not in DRAWABLE_ANGLES:
            raise ValueError(f"{lay.name}: the renderer draws a grating at "
                             f"{', '.join(map(str, DRAWABLE_ANGLES))} degrees, not {self.angle}")
        return a

    # -- geometry ---------------------------------------------------------
    def _ortho(self, lay):
        proc = lay.process
        p = proc.snap(self.pitch_um)
        w = max(proc.snap_up(lay.min_width), proc.snap(self.pitch_um * self.duty))
        if p - w < proc.snap_up(lay.min_space):
            raise ValueError(
                f"{lay.name}: grating pitch {self.pitch_um} um at duty {self.duty} "
                f"leaves less than the {lay.min_space} um minimum space")
        return p, w

    def _diag(self, lay):
        proc = lay.process
        g2 = 2 * proc.grid_dbu
        # Step of the line intercept c in y = +-x + c, a multiple of 10 nm.
        step = max(g2, int(round(self.pitch_um * math.sqrt(2) / (g2 * proc.dbu_um))) * g2)
        # Half-extent h of the perpendicular offset vector (h, -h): the line
        # width is 2*h*sqrt(2). h on the 5 nm grid keeps every corner on it.
        want_w = max(lay.min_width, self.pitch_um * self.duty)
        h = proc.snap_up(want_w / (2 * math.sqrt(2)))
        width_um = 2 * h * math.sqrt(2) * proc.dbu_um
        pitch_um = step / math.sqrt(2) * proc.dbu_um
        if pitch_um - width_um < lay.min_space - 1e-9:
            raise ValueError(
                f"{lay.name}: diagonal grating pitch {self.pitch_um} um at duty "
                f"{self.duty} leaves less than the {lay.min_space} um minimum space")
        return step, h, pitch_um, width_um

    def actual(self, lay) -> tuple[float, float]:
        """(pitch_um, line_width_um) as realised on the grid."""
        if self._angle(lay) in (0, 90):
            p, w = self._ortho(lay)
            return p * lay.process.dbu_um, w * lay.process.dbu_um
        _, _, p, w = self._diag(lay)
        return p, w

    def coverage(self, lay):
        p, w = self.actual(lay)
        return w / p

    def describe(self, lay):
        p, w = self.actual(lay)
        return f"grating {p:.3f} um pitch, {w:.3f} um lines, {self._angle(lay)} deg"

    # -- rendering --------------------------------------------------------
    def render(self, clip, lay):
        box = clip.bbox()
        if box.empty():
            return db.Region()
        a = self._angle(lay)
        if a in (0, 90):
            return self._render_ortho(clip, lay, box, horizontal=(a == 0))
        return self._render_diag(clip, lay, box, rising=(a == 45))

    def _render_ortho(self, clip, lay, box, horizontal):
        proc = lay.process
        p, w = self._ortho(lay)
        # Erode along the stripe width only and translate the centre-line
        # domain to the lower edge. An odd width needs one additional DBU
        # trimmed from the upper side before the symmetric erosion.
        half, odd = divmod(w, 2)
        x, y = (0, 1) if horizontal else (1, 0)
        inner = clip & clip.moved(-x, -y) if odd else clip
        inner = inner.sized(-x * half, -y * half, 2).moved(-x * half, -y * half)
        edges = db.Edges()
        if horizontal:
            for k in range(box.bottom // p - 1, box.top // p + 2):
                edges.insert(db.Edge(box.left - p, k * p, box.right + p, k * p))
        else:
            for k in range(box.left // p - 1, box.right // p + 2):
                edges.insert(db.Edge(k * p, box.bottom - p, k * p, box.top + p))
        min_len = max(proc.snap_up(lay.min_width),
                      int(math.ceil(lay.min_area_um2 / (w * proc.dbu_um) / proc.grid_um)) * proc.grid_dbu)
        out = db.Region()
        for e in (edges & inner).each():
            if horizontal:
                xa, xb = sorted((e.p1.x, e.p2.x))
                if xb - xa >= min_len:
                    out.insert(db.Box(xa, e.p1.y, xb, e.p1.y + w))
            else:
                ya, yb = sorted((e.p1.y, e.p2.y))
                if yb - ya >= min_len:
                    out.insert(db.Box(e.p1.x, ya, e.p1.x + w, yb))
        return out

    def _render_diag(self, clip, lay, box, rising):
        proc = lay.process
        step, h, _, _ = self._diag(lay)
        g2 = 2 * proc.grid_dbu
        # Pull the clip in so a line's full width fits wherever its centre
        # line does, then cut each centre line to the clip.
        inner = clip.sized(-h)
        if inner.is_empty():
            return db.Region()
        s = 1 if rising else -1
        # Intercepts: y = s*x + c. Range covering the box.
        corners = [(box.left, box.bottom), (box.left, box.top),
                   (box.right, box.bottom), (box.right, box.top)]
        cs = [y - s * x for x, y in corners]
        c0, c1 = min(cs) // step - 1, max(cs) // step + 1
        centre = db.Edges()
        for k in range(c0, c1 + 1):
            c = k * step
            x0, x1 = box.left - step, box.right + step
            centre.insert(db.Edge(x0, s * x0 + c, x1, s * x1 + c))
        segments = centre & inner
        min_len = max(lay.min_width, lay.min_area_um2 / (2 * h * math.sqrt(2) * proc.dbu_um))
        # Square-end gap along the line, in x: the ends must be min_space
        # apart measured along the line (a 45 degree run of dx is dx*sqrt(2)).
        min_gap_x = -(-int(math.ceil(lay.min_space / math.sqrt(2) / proc.dbu_um)) // g2) * g2
        by_line: dict[int, list[tuple[int, int]]] = {}
        for e in segments.each():
            xa, xb = sorted((e.p1.x, e.p2.x))
            # Snap ends inward to the 10 nm lattice so the square-end corners,
            # (x +- h, y -+ s*h), are on the 5 nm grid.
            xa = -(-xa // g2) * g2
            xb = (xb // g2) * g2
            by_line.setdefault(e.p1.y - s * e.p1.x, []).append((xa, xb))
        out = db.Region()
        for c, runs in by_line.items():
            kept: list[tuple[int, int]] = []
            for xa, xb in sorted(runs):
                if kept and xa - kept[-1][1] < min_gap_x:
                    xa = kept[-1][1] + min_gap_x  # trim this run's start
                if xb <= xa or (xb - xa) * math.sqrt(2) * proc.dbu_um < min_len:
                    continue
                kept.append((xa, xb))
            for xa, xb in kept:
                ya, yb = s * xa + c, s * xb + c
                # Offset vector perpendicular to the line: (h, -s*h).
                pts = [db.Point(xa + h, ya - s * h), db.Point(xb + h, yb - s * h),
                       db.Point(xb - h, yb + s * h), db.Point(xa - h, ya + s * h)]
                out.insert(db.Polygon(pts))
        return out


@dataclass(frozen=True)
class Posts(Pattern):
    """A square lattice of square posts: a two-dimensional grating.

    It diffracts along both lattice axes, so it shows colour from any of the
    four principal azimuths, where a line grating shows it from two.
    """

    pitch_um: float
    size_um: float = 0.0  # 0 = half the pitch

    def _ht(self, lay):
        size = self.size_um or self.pitch_um / 2
        return Halftone(level=(size / self.pitch_um) ** 2, cell_um=self.pitch_um)

    def render(self, clip, lay):
        return self._ht(lay).render(clip, lay)

    def coverage(self, lay):
        return self._ht(lay).coverage(lay)

    def describe(self, lay):
        mode, cell, size = self._ht(lay)._geometry(lay)
        return f"posts {size * lay.process.dbu_um:.3f} um on {cell * lay.process.dbu_um:.3f} um"


@dataclass(frozen=True)
class Recipe:
    """What one ink puts on each layer: a sorted tuple of (layer, pattern).
    The layer names are the process's; they are checked when the recipe is
    legalised, which is where the process is known."""

    items: tuple[tuple[str, Pattern], ...] = field(default_factory=tuple)

    @staticmethod
    def of(mapping: dict[str, Pattern]) -> "Recipe":
        return Recipe(tuple(sorted(mapping.items(), key=lambda kv: kv[0])))

    def layers(self):
        return dict(self.items)
