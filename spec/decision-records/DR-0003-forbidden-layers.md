# DR-0003: Forbidden layers, the owl on Tiny Tapeout's CMOS5L layers, and covering metal in the preview

Status: proposed

Date: 2026-12-27. Proposed in #69, step 4 of the plan in #67.

[DR-0005](DR-0005-owl-nofill.md) proposes the subsequent amendment to D3
and records the owl's revised marker selection.

## Context

A shuttle may keep layers for itself. Tiny Tapeout's CMOS5L precheck
rejects any GDS layer/datatype not on
`valid_layers_ihp_sg13cmos5l` (`TinyTapeout/tt-support-tools`,
`precheck/tech_data.py`, commit `d66cf179`), and that list has
`TopMetal1.nofill` and `prBoundary.*` but not `TopMetal1.drawing` (126/0)
or `NoMetFiller` (160/0). Until now a build could not say which layers it
may not use: an ink only had to name a layer the process has, the writer
drew the fill-exclusion marker on every macro, and the LEF obstructed every
routing metal.

[DR-0002](DR-0002-ihp-processes.md) records that IHP macros use prBoundary
(189/0) and NoMetFiller (160/0) and obstruct every routing metal over the
fill exclusion. The owl built for Tiny Tapeout cannot meet that as written.
This record is the exception; no row or bound of
[DR-0001](DR-0001-target-spec.md) changes.

## Decision

**D1. A build may forbid layers.** A spec's `forbid` names metals of its
process, or `fill_exclusion` for the process's fill-exclusion marker; the
PR boundary is the macro's outline and cannot be forbidden. A forbidden
metal gets no shapes in the GDS and no obstruction in the LEF. A recipe or
an ink that needs a forbidden layer fails, naming the layer; nothing is
dropped silently. A forbidden `fill_exclusion` leaves the marker out of the
GDS. The build JSON records what was forbidden.

**D2. The owl on SG13CMOS5L is built for the Tiny Tapeout allowlist.**
`art/owl/sg13cmos5l.yaml` builds `sg13cmos5l_owl`, 140 × 140 µm, with
`forbid: [TopMetal1, Metal1, Metal4, fill_exclusion]`. It draws Metal2 and
Metal3 only and obstructs those two only. Metal1 and Metal4 are on the
allowlist but belong to the integrating design (standard-cell rails, PDN
straps), so the macro neither draws nor obstructs them. TopMetal1.drawing
and NoMetFiller are not on the allowlist and are not drawn.

**D3. That macro carries no fill keep-out.** Because `fill_exclusion` is
forbidden, nothing marks the art as closed to the die's dummy fill. The
docs say so; the art is not protected from fill.

**D4. A preview may assume covering metal, as a prediction.** A spec's
`cover` names, layer to pattern, metal the integrating die lays over the
artwork: fill or power straps. It is resolved over the recipe grid: where it
covers a pixel, that pixel shows the covering layer as flat metal and the
rest of the pixel the recipe. It changes no macro file. Each view gets a
second preview, `*.covered.png`; every preview's JSON entry says
`prediction: true` and names the covering metal it assumed.

## Rationale

**D1.** An allowlist is the shuttle's statement of the layers it reserves.
The honest generator response is to not use them, explicitly, and to fail
loudly when an artwork asks for one. Silently dropping the layer would
change the picture; raising names the layer the spec author must rework.
The marker is forbidden by a role name because the process description has
no layer name for it, only the role.

**D2.** Among the layers the allowlist permits, which the owl uses is a
design choice. Metal2 and Metal3 mirror the reference generator of the
Tiny Tapeout project that first drew this mark on the stack, which leaves
Metal1 and Metal4 to the design. The strokes are second-order gratings at
40 % duty because every ordinary metal of the stack needs 0.6 µm between
shapes, which leaves no first-order pitch for cyan or orange at 60°; the
glow is a third-order dot lattice so it stays dimmer than the strokes.

**D3.** The alternative, drawing `Metal2.nofill` and `Metal3.nofill`
(10/23, 30/23), which are on the allowlist, would need the process
description to carry a marker per metal. That is a larger change than this
issue's, and it is left as follow-up work. Until then the record says what
the macro does not do.

**D4.** The owl on a Tiny Tapeout tile sits under the PDN. A preview that
ignores the straps predicts a picture no one will see. Modelling the cover
as resolved geometry, rather than as an area fraction folded into every
pixel, is what makes a strap show as a strap; a screen finer than a pixel
still reads as its coverage. The cover is never drawn by the build, and
the preview is labelled a prediction because no photograph exists.

## Where it lives

- `Process.forbidden` in `src/gf180_chip_art/process.py` resolves and
  checks a `forbid` list; `FILL_EXCLUSION` is the marker's name.
- `legalize` in `src/gf180_chip_art/legalize.py` fails on a recipe that
  needs a forbidden layer.
- `write_macro` and `build` in `src/gf180_chip_art/build.py` leave the
  marker and the obstructions out, record `forbidden_layers` in the build
  JSON, and write the covered previews (`covering`, `preview`).
- `ArtSpec` in `src/gf180_chip_art/compose.py` reads `forbid` and `cover`
  from a spec and refuses an ink that needs a forbidden layer.
- The allowlist is recorded with its upstream commit, path and blob, and
  the PDK pin it was resolved through, in
  `tests/data/tinytapeout_sg13cmos5l_valid_layers.yaml`.

## Consequences

- Row T4's expectation that a macro carries the fill-exclusion marker and
  obstructs every metal now holds for every committed macro **on the layers
  its spec does not forbid**. `tests/test_committed_macros.py` reads each
  macro's forbidden layers from its spec, holds the GDS and LEF to them,
  and fails a macro that draws or obstructs a forbidden layer. No gf180mcuD
  macro forbids anything, so nothing changes for the fifteen gf180mcuD
  cells: their GDS, LEF, Verilog and Liberty are byte-identical.
- `tests/test_committed_macros.py` holds every layer/datatype in
  `sg13cmos5l_owl.gds` to the recorded allowlist;
  `tests/test_ihp_pdk_facts.py` checks the record's names against the
  pinned `.lyp`.
- `sg13cmos5l_owl` passes the SG13CMOS5L main, antenna, density and maximal
  decks against its empty control, with zero legaliser removals, and is in
  `layout/pdk-drc.jsonl` and `layout/area.json` (its fill-exclusion area is
  0). CI reruns the deck and rebuilds it byte for byte.
- Every preview entry in every build JSON now carries `prediction: true`
  and `covering_metal`; the committed gf180mcuD JSONs gained these keys and
  the `process` key on rebuild. Previews and JSON reports are not compared
  byte for byte, and the gf180mcuD preview pictures did not change.
- The allowlist is recorded, not extended. If Tiny Tapeout changes it, the
  record is re-vendored with the new commit; a macro is never made to pass
  by editing the list.
- This is a process record: no target row or bound of DR-0001 changes. It
  needs the EE review, and the operator decides whether a market review is
  also wanted.

## References

- [`spec/target-spec.md`](../target-spec.md), row T4; DR-0001 D2;
  [DR-0002](DR-0002-ihp-processes.md).
- `art/owl/sg13cmos5l.yaml` and `art/owl/build/sg13cmos5l_owl.*`.
- `scripts/pdk_drc.py`, `layout/pdk-drc.jsonl`, `layout/area.json`.
- `tests/test_forbid.py`, `tests/test_cover.py`,
  `tests/test_committed_macros.py`, `tests/test_ihp_pdk_facts.py`.
