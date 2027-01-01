# DR-0001: Decisions behind the target specification

Status: RATIFIED

Date: 2026-12-19. Proposed in #20.

## Context

This record covers the four design choices behind the gf180mcuD
[target specification](../target-spec.md), and the reason for T6's colour
threshold. It takes effect on merge with the specification. DR-0002 through
DR-0005 describe the other processes.

## D1. An empty cell is the control, and nine whole-die rules are measured against it

**Decision.** Every committed gf180mcuD macro is judged by the PDK's own KLayout
deck for variant D, run flat. The same deck also runs on a control with the
macro's top cell name, database unit and boundary layers (PR boundary 0/0 and
PMNDMY 152/5) and nothing drawn. For nine rules, `DCF.1a`, `DCF.1b`, `M1.4` to
`M5.4`, `MT.3` and `PL.8`, only findings above the control's count are the
artwork's. Every other rule counts in full wherever the artwork fires it, and
any other rule firing on the control fails the run.

**Rationale.** Those nine rules are about the whole die, not about a macro:
metal, COMP and poly coverage, and the requirement that open areas be filled
with dummy COMP. On a lone, mostly empty macro they always fire, as they do on
the template's own logo. On the die the flow's fill meets them and the
precheck checks them. Subtracting a measured control, rather than skipping
rules by name, keeps the control honest: a rule the empty cell trips for any
other reason is no baseline and stops the run. No rule outside the nine is
ever subtracted.

**Where it lives.** `scripts/pdk_drc.py` defines the `GF180` runset with
`DECK`, `VARIANT` and `DIE_RULES`. `control_for()` copies the boundary layers
identified by the process description and `verdict()` applies the rule.
`tests/test_pdk_drc.py` pins the nine names and the arithmetic. The control
replaced a list of rule names in commit `cb3677e`. Pull request #14 narrowed
the subtraction to these nine rules (issue #12).
Pull request #23 added the pinned verdict per macro in `layout/pdk-drc.jsonl`
and its offline check, `scripts/check_drc_records.py` (issue #21).

**Consequences.** A macro passes alone only if its empty outline is itself
clean apart from the nine rules. A finding on any other rule is always the
artwork's to fix, and the fix is a change to the generator, never to the list
of rules. T1 is bounded by the [gf180mcuD manual scope](../target-spec.md#gf180mcud-manual-scope).
For example, the deck omits slot staggering and some dummy-metal layout
rules. The integrating die must check its own fill and whole-die density.

## D2. Floating metal only: no vias, no nets, no front-end layers

**Decision.** An artwork draws on Metal1 to Metal5 and on nothing else. It
writes no via, has no pin and no port, and connects to no net. Its only other
layers are the PR boundary (0/0) and PMNDMY (152/5) that frame it, as the
wafer.space template's own logo does.

**Rationale.** The template's logo shows the back end alone is enough to make
a picture. Front-end layers (poly, active, silicide block) would add colours
the back end cannot make, but floating poly and active need implant, well and
density handling of their own, and their own DRC coverage, before anything may
be drawn on them. Until that exists the block stays floating metal. With no via,
pin or port, the artwork has no galvanic connection to any net of the die.

That is all the layout shows. A floating plate still couples capacitively to
the metal around it. Near two nets it adds at most C₁C₂/(C₁+C₂) between them.
That is the value if it couples to nothing else, and coupling to the substrate
or other metal lowers it. It also adds load to a single net. The LEF
obstructions keep routing off the artwork's metals inside the keep-out, but not
away from its edges.

**Where it lives.** `src/gf180_chip_art/processes/gf180mcuD.yaml` lists the
metals and their GDS pairs under `layers`. Its `pr_boundary` and
`fill_exclusion` give the PR boundary and PMNDMY. `write_macro` in
`src/gf180_chip_art/build.py` emits the geometry and the views: a LEF macro of
class `BLOCK` with an obstruction on every metal and no pin, a Verilog
blackbox module with no ports, and an empty Liberty cell. The committed files
under `art/*/build/` are what it wrote.

**Consequences.** The router is kept clear of the artwork by the LEF
obstructions, and the flow's dummy fill stays out by PMNDMY. In the five
macros built with a keep-out staircase (the four bevelled-corner variants and
the triangular `corner_swatch`), PMNDMY and the obstructions are that
staircase of boxes instead of one box over the whole macro. There is nothing
to simulate and no net for LVS to compare, so the PDK deck is the whole of this
block's layout verification. The integrating die checks parasitic coupling
with its own extraction, which matters most for sensitive nets beside or under
the artwork. A front-end colour waits on a roadmap item that brings
its own DRC coverage; that is the stretch of row T4.

## D3. Every vertex on the 5 nm grid, edges only at 0, 45, 90 and 135 degrees

**Decision.** Everything the generator writes has every vertex on the 5 nm
grid and every edge at 0, 45, 90 or 135 degrees. Each pattern places its
vertices on that grid. The legaliser checks angles with the deck's own
primitives and reports any removals. An off-grid vertex on a polygon's outer
contour fails the build. On the committed macros,
`tests/test_committed_macros.py` and the PDK deck check hole vertices too.

**Rationale.** The PDK's deck flags an off-grid vertex (`OFFGRID`) and an edge
at any other angle (`ACUTE`) on every drawn layer. Snapping at the source
makes every pattern legal by construction, including where two patterns meet,
and the final check is a net rather than part of the design.

**Where it lives.** `src/gf180_chip_art/processes/gf180mcuD.yaml` sets
`dbu_um`, `grid_um` and `legal_angles`. `Process` in
`src/gf180_chip_art/process.py` derives `grid_dbu` and provides `snap()`
and `snap_up()`. `src/gf180_chip_art/patterns.py` anchors every pattern to
the global origin so it continues seamlessly across pixels. Diagonal gratings get
square ends so no acute corner reaches the edge of a region. In
`src/gf180_chip_art/legalize.py`, `violations()` flags edges at other angles,
`offgrid()` counts off-grid vertices on outer contours, not holes, and
`legalize()` raises if any survive.
`tests/test_legal.py` asserts both for every layer of each random mixture.

**Consequences.** A grating can face only four ways. A line at another angle
can only be approximated by a staircase, which is a roadmap item, not
something the generator draws today. Horizontal and vertical gratings have
widths and pitches in multiples of 5 nm. For 45° and 135° gratings, the
intercept `c` of successive centre lines (`y = ±x + c`) advances by a step
that is a multiple of 10 nm. The perpendicular pitch is that step divided
by √2. For a desired width `w` (the larger of the requested line width
and the layer minimum), the generator rounds `w / (2√2)` up to the 5 nm
grid to get the offset along each axis, `h`. The perpendicular width is
`2√2 × h`.

## D4. The default owl is 140 µm, sized for a die corner

**Decision.** The default owl macro is 140 × 140 µm. Sizes of 200 × 200 µm and
300 × 300 µm are built for the core and are a stretch, not the default.

**Rationale.** The PDK's corner cell, `gf180mcu_fd_io__cor`, draws nothing but
its outline (0/0) in a square at its outer corner. At the PDK commit CI pins
(`90e033ba`) the square is 144.89 µm on Metal1, at least 144.90 µm on the other
four metals, and at least 144.73 µm on every other layer. The template's
own logo, at 143.25 µm, fits the same square. A 140 µm owl placed at the
cell's origin clears the cell's metal by 4.89 µm, and by less if it is moved
inwards. The integrating die decides how much area to spend, so the
default stays small and a committed macro is not grown without a reason.

**Where it lives.** The README's "The owl" section and the variant comments in
`art/owl/owl.yaml` state the rationale and the sizes. The committed
`size_um` in `art/owl/build/gf180_chip_art__owl_140.json`,
`gf180_chip_art__owl_200.json` and `gf180_chip_art__owl_300.json` is what
`write_macro` wrote from them; the 140 µm variant uses a 0.4 µm pixel, finer
than the 0.5 µm of the others, so the owl fits its square.
`test_corner_cell_leaves_room_for_the_140_um_owl` in `tests/test_pdk_facts.py`
measures the corner cell, and CI runs it on the pinned PDK.

**Consequences.** The measurement covers the corner cell alone. It does not show
that the owl fits a particular die, which may place a seal ring, a marker or
fill there. Check the placed macro with the die's own DRC and review
[§14.6.2 corner guidance](../target-spec.md#gf180mcud-manual-scope)
separately. A placement at the die corner would fall inside the manual's
300 µm clearance.
The 200 and 300 µm sizes spend core area, so they are used only if area remains at the
freeze. The 166 × 122 µm variant with a bevelled corner is a later, tighter
corner fit that row T5 neither requires nor scores. This is row T5.

## The T6 colour threshold

A T6 sample starts a new colour when it is at least 0.04 in CIE 1976 u′v′ from
the first sample of every group so far. The 0.04 is a convention, adopted from
the scorer's default (#84), not a limit measured on silicon. It is about ten times 0.004, a step often taken
as just noticeable, so small reading errors should not add colours.

The model predicts exactly six colours at elevation 60° for azimuths 0° and
45° (5600 K, NA 0.05, tiles of luminance 0.001 or more). That leaves no margin
over the stretch of six in those views. The count there is still six at a
threshold of 0.06. These are predictions, not measurements.

## The T7 wavelength bound

The 15 nm stretch is also a convention, carried from the README's table. It is
not derived from a measured difference between the model and silicon. The
scorer's simulated photographs bound its reading error only.

## Not decided here

- The target and stretch values. They are carried from the README's table
  unchanged.
- The silicon measurements for T6 and T7. The
  [scoring rules](../target-spec.md#silicon-rows) require a `measurements/`
  record before either stretch can be assessed.
- Front-end layers. They are the stretch of row T4 and need their own DRC
  coverage first.

## References

- [`spec/target-spec.md`](../target-spec.md), rows T1, T4, T5 and T6.
- README: "Status", "How it works" and "The owl".
- `scripts/pdk_drc.py`, `scripts/check_drc_records.py` and
  `layout/pdk-drc.jsonl`.
- Under `src/gf180_chip_art/`, see `processes/gf180mcuD.yaml`, `process.py`,
  `patterns.py`, `legalize.py` and `build.py`.
