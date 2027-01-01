# DR-0005 — Per-metal fill exclusion for the Tiny Tapeout SG13CMOS5L owl

Status: RATIFIED

Date: 2026-12-31. Proposed in #94 as an amendment to
[DR-0003 D2 and D3](DR-0003-forbidden-layers.md#decision).

## Decision

Reserve the full 140 × 140 µm footprint from dummy fill on Metal2 and Metal3.
The owl's build spec selects `nofill: [Metal2.nofill, Metal3.nofill]`.
Metal2.nofill (10/23) covers the Metal2 strokes and the spaces between them.
Metal3.nofill (30/23) does the same for the Metal3 glow. The pinned IHP
metal-fill macro subtracts each marker from its metal's fillable region
before placing filler shapes. Both markers are on Tiny Tapeout's allowlist,
which excludes the process-wide NoMetFiller (160/0).
[IHP metal-fill macro](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.tech/klayout/tech/macros/sg13cmos5l_filler_Metal.lym#L202-L218)
and [pinned allowlist](../../tests/data/tinytapeout_sg13cmos5l_valid_layers.yaml).

The spec continues to forbid Metal1, Metal4 and TopMetal1 as in DR-0003 D2.
The LEF obstructs Metal2 and Metal3. The integrating die may route its own
Metal4 straps across the owl, as the covered previews assume.

## Build and verification

A process description supplies the GDS pair for each selectable metal's
`nofill` purpose. A build spec can select one or more by name. Omitting
`nofill` uses the process defaults, and `forbid: [fill_exclusion]` suppresses
them. Selecting an unavailable marker or both selecting and forbidding fill
exclusion fails the build.

The committed-macro tests check all five GDS layers against the pinned
allowlist and compare each marker separately with its metal and the boundary.
The empty control carries the boundary and both markers. The main, antenna,
density and maximal decks report zero artwork-caused violations for the
rebuilt GDS. The measured keep-out is the union of the two markers,
19,600 µm². Both records identify the GDS by SHA-256.
[DRC ledger](../../layout/pdk-drc.jsonl), [area record](../../layout/area.json)
and [IHP manual scope](../target-spec.md#ihp-manual-scope). The macro
run checks marker geometry. The die must still generate fill under CMOS5L
§5.16 note 2 and verify that the resulting Metal2 and Metal3 fill respects
both exclusions.

This process record requires EE review.
