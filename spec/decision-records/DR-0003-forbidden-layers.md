# DR-0003: Forbidden layers, the owl on Tiny Tapeout's CMOS5L layers, and covering metal in the preview

Status: RATIFIED

Date: 2026-12-27. Proposed in #69, step 4 of the plan in #67.

[DR-0005](DR-0005-owl-nofill.md) replaces the ban on `fill_exclusion` in D2
and the absence of a keep-out in D3. Both decisions below incorporate that
amendment. The forbidden metals and LEF obstructions are unchanged.

## Context

A shuttle may keep layers for itself. Tiny Tapeout's CMOS5L precheck
rejects any GDS layer/datatype not on
`valid_layers_ihp_sg13cmos5l` (`TinyTapeout/tt-support-tools`,
`precheck/tech_data.py`, commit `d66cf179`), and that list has
`TopMetal1.nofill` and `prBoundary.*` but not `TopMetal1.drawing` (126/0)
or `NoMetFiller` (160/0).

By default IHP macros use prBoundary (189/0) and NoMetFiller (160/0) and
obstruct every routing metal over the fill exclusion under
[DR-0002](DR-0002-ihp-processes.md). The owl built for Tiny Tapeout needs
an exception to those defaults. The gf180mcuD targets remain unchanged.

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
`forbid: [TopMetal1, Metal1, Metal4]`. It draws Metal2 and
Metal3 only and obstructs those two only. Metal1 and Metal4 are on the
allowlist but belong to the integrating design (standard-cell rails, PDN
straps), so the macro neither draws nor obstructs them. TopMetal1.drawing
and NoMetFiller are not on the allowlist and are not drawn.

**D3. The owl reserves Metal2 and Metal3 from dummy fill.** The build selects
`nofill: [Metal2.nofill, Metal3.nofill]` in place of NoMetFiller. Each
marker covers the full footprint on its own metal.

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
40 % duty because the generator keeps every gap on the stack's ordinary
metals at 0.60 µm or more. That is the generator's conservative choice: it
applies the largest of the deck's spacing rules for these metals (`.b`, `.e`,
`.f` and `.i`) to every gap, including gaps where the deck allows less. At
40 % duty it makes the pitch at least 1 µm,
which leaves no first-order pitch for cyan or orange at 60°.

The glow is a third-order dot lattice on Metal3. That is a design choice, not
a promise that the glow is dimmer than the strokes: diffraction efficiency
depends on duty as well as order. In the optics model, at 60° elevation, 0°
azimuth, NA 0.05 and 5600 K, the glow is dimmer than the stroke of its colour
at four of the five halftone levels and about twice as bright at the 80 %
level. Relative luminance there is 0.001384 against 0.000698 for cyan and
0.003551 against 0.001793 for orange. Other views give other orderings.
`tests/test_compose.py` checks these figures. They are predictions.

**D3.** The allowlist accepts both markers (10/23 and 30/23). The pinned
IHP fill macro reads them independently, so the die can still use its own
layers while keeping fill out of the strokes and glow.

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
- `write_macro` and `build` in `src/gf180_chip_art/build.py` use
  `Process.fill_markers` for the keep-out, omit forbidden obstructions,
  record `forbidden_layers` and any `nofill` selection in the build JSON,
  and write the covered previews (`covering`, `preview`).
- `ArtSpec` in `src/gf180_chip_art/compose.py` reads `forbid` and `cover`
  from a spec and refuses an ink that needs a forbidden layer.
- The allowlist is recorded with its upstream commit, path and blob, and
  the PDK pin it was resolved through, in
  `tests/data/tinytapeout_sg13cmos5l_valid_layers.yaml`.

## Consequences

- Row T4 applies to gf180mcuD. No committed gf180mcuD macro forbids
  anything. Across processes, `tests/test_committed_macros.py` reads
  each macro's forbidden layers from its spec and fails a macro that
  draws or obstructs a forbidden layer.
- `tests/test_committed_macros.py` holds every layer/datatype in
  `sg13cmos5l_owl.gds` to the recorded allowlist;
  `tests/test_ihp_pdk_facts.py` checks the record's names against the
  pinned `.lyp`.
- `sg13cmos5l_owl` passes the SG13CMOS5L main, antenna, density and maximal
  decks against its empty control, with zero legaliser removals, and is in
  `layout/pdk-drc.jsonl` and `layout/area.json`. The
  [IHP manual scope](../target-spec.md#ihp-manual-scope) limits that
  verdict. The CMOS5L decks check grid and acute angles on both nofill
  layers. DR-0005 records how the filler uses them. The union of the two
  keep-outs measures 19,600 µm². CI reruns the decks and rebuilds the
  macro byte for byte.
- Every preview entry in every build JSON now carries `prediction: true`
  and `covering_metal`; the committed gf180mcuD JSONs gained these keys and
  the `process` key on rebuild. Previews and JSON reports are not compared
  byte for byte, and the gf180mcuD preview pictures did not change.
- The allowlist is recorded, not extended. If Tiny Tapeout changes it, the
  record is re-vendored with the new commit; a macro is never made to pass
  by editing the list.
- This process record requires EE review.

## References

- [`spec/target-spec.md`](../target-spec.md), row T4; DR-0001 D2;
  [DR-0002](DR-0002-ihp-processes.md).
- `art/owl/sg13cmos5l.yaml` and `art/owl/build/sg13cmos5l_owl.*`.
- `scripts/pdk_drc.py`, `layout/pdk-drc.jsonl`, `layout/area.json`.
- `tests/test_forbid.py`, `tests/test_cover.py`,
  `tests/test_committed_macros.py`, `tests/test_ihp_pdk_facts.py`.
