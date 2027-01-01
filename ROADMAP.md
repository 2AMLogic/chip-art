# Roadmap

chip-art turns an image into a DRC-clean hard macro of floating metal
on four processes, choosing for every pixel among thin-film interference,
halftones and diffraction gratings ([README](README.md)). The
[target specification](spec/target-spec.md) calls for recorded evidence
for seven rows on gf180mcuD. Scoring the last two requires photographs of
silicon under `measurements/`. Until then colours are model predictions.

The block draws metal only today: no vias, no nets, no front-end layers.
Front-end layers have their own prerequisites (see [Later](#later)), and
whether to schedule them before silicon is an
[open question](#open-direction-questions).

This file orders the work. The evidence as of 2027-01-01 (`main` at
`615aad7`) is in [`layout/pdk-drc.jsonl`](layout/pdk-drc.jsonl),
[`layout/area.json`](layout/area.json), the build JSONs under `art/*/build/`
and the CI workflow, and the targets are in [`spec/`](spec/README.md).
`WORK_PLAN.md` is a generated snapshot of the tracker, not direction.

## Where it stands

Done and evidenced on `main`:

- **22 committed macros** (15 gf180mcuD, five IHP and two sky130A), listed in the
  [README's Status section](README.md#status).
- **Design stage `layout-DRC-LVS-clean`** (#25). Every macro is clean under
  its process's own KLayout runset against an empty-cell control,
  recorded per macro in [`layout/pdk-drc.jsonl`](layout/pdk-drc.jsonl) (#21)
  and repeated and cross-checked by CI (#24). The macros are floating metal
  with no nets, so LVS is inapplicable and no LVS comparison was performed.
- **Measured area** 0.00225–0.249081 mm² (PR-boundary area, smallest to largest
  macro), in [`layout/area.json`](layout/area.json), bound to the clean DRC
  record for each GDS (#40).
- **Spec rows T1 to T5 are scored by CI**: T1 by the `pdk-drc` job, T3 by the
  rebuild-and-diff step, T2, T4 and T5 by `tests/test_committed_macros.py`
  (#35). The T5 stretch sizes (200 and 300 µm owl) are committed.
- **The target spec and five decision records** are in
  [`spec/`](spec/README.md). CI keeps the README and spec targets identical.

Not done:

- **Nothing has been seen on silicon.** `measurements/` does not exist, so
  T6 and T7 cannot be scored and bright-field colours especially are guesses
  ([README](README.md#status)).

## Now

- **Ratification (#99).** The target specification and DR-0001 through
  DR-0005 carry `Status: RATIFIED`, effective when the PR for #99 merges.
  The [README](README.md#target-specification) and [`CLAUDE.md`](CLAUDE.md)
  require independent EE and market reviews to approve the final head before
  merge. The operator can veto for 24 hours afterwards.

## Next

- **Score the silicon rows when photographs are available.** The
  [specification](spec/target-spec.md#silicon-rows) defines how to count
  distinct colours in one oblique view for T6 and compare dominant
  wavelengths per grating tile for T7.

## Later

Both are named as roadmap items in the README and DR-0001, with no issue and
no design yet:

- **Front-end layers** (poly, active, silicide block), the stretch of T4.
  They add colours the back end cannot make, and need implant, well and
  density handling and their own DRC coverage before anything is drawn on
  them (DR-0001 D2).
- **Gratings at any angle**, by staircase approximation. The gf180mcuD
  deck allows only 0, 45, 90 and 135 degree edges and the generator keeps to
  them on every process, so a grating faces only four ways today (DR-0001 D3).

## Blocked and waiting

- **Measured colour (T6, T7), and the `silicon` design stage.** Blocked on a
  photograph of the calibration swatch on a real die. The record it needs
  (what was photographed, the photograph, the viewing setup, the score) is
  specified under [Silicon rows](spec/target-spec.md#silicon-rows). No agent
  can produce it.

## Not planned

Ruled out by [`CLAUDE.md`](CLAUDE.md) and DR-0001:

- **Vias, pins, ports or any connection to a net.** Floating metal only.
- **Waiving or skipping a DRC rule by name**, or accepting a non-zero
  legaliser removal count on committed artwork. A finding is a generator bug.
- **Growing a committed macro without a reason in the PR.** An artwork's size
  is the integrating die's decision; defaults stay small.
- **Presenting a predicted colour as measured.**
- **Relicensing a mark, or copying one** into examples, tests or other
  artwork.
- **Relaxing the spec to make a result pass.** A target changes only through
  a decision record.
- **A simulation flow.** The block has no circuit.

## Open direction questions

1. Is there a die and a run on which the calibration swatch (`swatch` or
   `corner_swatch`) will be fabricated and photographed, and who commits the
   `measurements/` record? The repository names no run.
2. Of the two "Later" items, front-end layers and staircase gratings at any
   angle, which comes first, and should either be started before silicon
   measurements exist to calibrate the optics model?
3. The design-stage ladder has `extracted-verified` between the current rung
   and `silicon`. What, if anything, does that rung mean for a netless
   floating-metal macro, in the way #25 decided the LVS reading?
4. Is more artwork (new marks or new sizes) wanted, or is the committed set
   of 22 macros the intended set until silicon comes back?
