# Target specification

Status: RATIFIED

The merge of this PR ratifies this specification and DR-0001 through DR-0005
(PR #100, for issue #99).
The [ratification process](../README.md#target-specification) requires EE
and market reviews to approve the same head before merge. The operator can
veto for 24 hours afterwards.
The values proposed in #20 are unchanged. Changing a target requires a
decision record.

For T6 and T7, ratification fixes the scoring rules and the stretch values. It
does not say that either is met. Both results are **pending**: no silicon has
been photographed, and the model's predictions do not count as a result.

## Scope of the block

The block makes pictures in metal and nothing else. The targets below describe
floating-metal artwork on gf180mcuD (five metal layers, 11 kÅ top metal), shaped like a mark
and DRC-clean under the PDK's own KLayout runset, delivered as a hard macro.
It has no via, no net and no front-end layer. An artwork's size is die area,
which is the integrating die's decision, so defaults stay small.
[DR-0001](decision-records/DR-0001-target-spec.md) records the decisions this
rests on. The [process records](README.md) cover IHP SG13G2, SG13CMOS5L
and sky130A. CI also checks those macros against their own layers and decks.

## Reading a row

- **Target** is what a committed macro has to meet. **Stretch** is a value to
  aim at beyond the target; a blank stretch cell means none is set.
- A target of `—` means none is set either. Both such rows are measured on
  silicon and nothing has been seen on silicon, so they cannot be scored
  today. [Silicon rows](#silicon-rows) says what record would score them.
- The `Parameter`, `Target` and `Stretch` cells repeat the README's table cell
  for cell, in the same order. `tests/test_target_spec.py` fails when the two
  tables differ, whichever one was edited.
- **Evidence** names what scores the row: a job or step of
  [the CI workflow](../.github/workflows/ci.yml), a test, or a committed
  record.

## Targets

| ID | Parameter | Target | Stretch | Test condition | Evidence |
|---|---|---|---|---|---|
| T1 | PDK DRC, every committed macro (KLayout runset, variant D) | 0 artwork violations after the nine whole-die control adjustments, with no unexpected control findings |  | The PDK's own deck (`gf180mcuD/libs.tech/klayout/tech/drc/gf180mcu.drc`, variant D, flat run) is run on each committed gf180mcuD macro and again on an empty cell with the same outline. For the nine whole-die rules (`DCF.1a`, `DCF.1b`, `M1.4` to `M5.4`, `MT.3`, `PL.8`) only findings above the empty cell's count score. Every other rule must find nothing on either cell. | CI job `pdk-drc`, step "Full PDK DRC deck on every committed macro (with empty-cell control)": `scripts/pdk_drc.py` exits 0, and its `drc-reports` artifact holds the reports. The next step checks the [deck coverage](#drc-coverage) record. The pinned verdict per macro is `layout/pdk-drc.jsonl`, which `scripts/check_drc_records.py` re-checks offline in CI job `test`, step "Check committed PDK DRC records". |
| T2 | Legaliser removals, committed artwork and randomized mixtures | 0 polygons |  | `polygons_removed_by_legaliser` is 0 on every layer of each committed build JSON (`art/*/build/*.json`), and the legaliser removes nothing from the randomized mixtures and the swatches that `tests/test_legal.py` builds (one for each of the four shipped processes plus the gf180mcuD corner swatch). | The committed half is asserted by `tests/test_committed_macros.py`, which reads every layer entry of the build JSONs that `src/gf180_chip_art/build.py` writes, and the randomized and swatch half by `tests/test_legal.py`; both run in CI job `test`, step "Unit tests". |
| T3 | Rebuild reproducibility (GDS, LEF, .v, .lib) | byte-identical |  | Rebuilding every committed macro from its committed spec (`chip-art build` for each `art/*/*.yaml`, then `chip-art swatch` once per shipped process and `chip-art corner-swatch`) leaves every GDS, LEF, Verilog and Liberty file byte-identical to the committed one. Previews and JSON reports are not compared: they carry floating-point colour and may differ in the last bit. | CI job `test`, step "Committed macros are what the generator makes": `scripts/check_committed_macros.py` rebuilds into a temporary directory and requires the same set of GDS, LEF, Verilog and Liberty files as git tracks under `art/`, each byte-identical. |
| T4 | Layers used | Metal1–Metal5 drawn, 0/0 boundary, 152/5 PMNDMY; no vias, no nets | front-end layers with full DRC coverage | Each committed gf180mcuD macro's GDS carries drawn shapes only on Metal1 (34/0), Metal2 (36/0), Metal3 (42/0), Metal4 (46/0) and Metal5 (81/0), framed by the PR boundary (0/0) and PMNDMY (152/5), with nothing on a via or front-end layer. Its LEF declares an obstruction on every metal and no pin, its Verilog module has no ports and its Liberty cell is empty, so it has no terminal for a net. This is a check of connectivity, not of parasitic coupling. The stretch is scored the same way once poly, active and silicide block are drawn, each with a deck-equivalent check in `src/gf180_chip_art/legalize.py` and a clean run of T1. | Asserted by `tests/test_committed_macros.py`, run in CI job `test`, step "Unit tests". It reads every committed gf180mcuD GDS with the KLayout API and checks each drawn layer against the IDs above and each vertex against the 5 nm grid, and reads the views that `write_macro` in `src/gf180_chip_art/build.py` emits: the LEF must declare `CLASS BLOCK`, no pin and an obstruction on every metal that matches PMNDMY, the Verilog module must have no port and the Liberty cell must be empty. The layer list and IDs live in the gf180mcuD process description `src/gf180_chip_art/processes/gf180mcuD.yaml` (`layers`, `pr_boundary`, `fill_exclusion`). |
| T5 | Owl macro area | 140 × 140 µm (corner) | 200 and 300 µm (core) | `size_um` reads 140 × 140 µm in `art/owl/build/gf180_chip_art__owl_140.json`. The stretch scores when it reads 200 × 200 µm in `gf180_chip_art__owl_200.json` and 300 × 300 µm in `gf180_chip_art__owl_300.json`. The `SIZE` line of each LEF says the same. | Asserted by `tests/test_committed_macros.py`, run in CI job `test`, step "Unit tests": the build JSONs, which `write_macro` in `src/gf180_chip_art/build.py` writes from `size_um` in `art/owl/owl.yaml`, must read those sizes, and so must the PR boundary box of each GDS, the `SIZE` line of each LEF and the README's macro table. The corner rationale is in the README's "The owl" section and in [DR-0001](decision-records/DR-0001-target-spec.md). |
| T6 | Distinct colours under one oblique view, measured on silicon | — | ≥ 6 | Once the calibration-swatch record exists, count at least six distinct colours in one oblique photograph of the gf180mcuD calibration swatch on silicon, using the [T6 sampling and grouping rule](#t6-counting-colours). | Awaiting the [silicon record](#silicon-rows) with the photograph, setup and `chip-art score` result under `measurements/`. |
| T7 | Predicted vs measured hue, swatch gratings | — | within 15 nm dominant wavelength | Every line-grating tile of the gf180mcuD swatch, except tiles 115, 116 and 117, whose gratings are hidden under solid Metal3, must have usable measured and predicted dominant wavelengths for the same recipe and view, with an absolute difference of at most 15 nm. See the [T7 comparison](#t7-comparing-gratings). | Awaiting the [silicon record](#silicon-rows) with a comparison for each of the 84 grating tiles T7 covers, using `score.wavelength` for both values. |

## Silicon rows

T6 and T7 are the only rows nothing in this repository can score. Every colour
in the README and in the build previews is the optics model's prediction, and
the passivation stack over the top metal is an assumption. Neither row can be
read as met until the calibration swatch has been photographed on silicon and
the photograph and its viewing setup are committed under `measurements/`.
Both rows use the tiles of the gf180mcuD rectangular swatch,
`gf180_chip_art__swatch`. T6 takes its count from one oblique photograph.

Each record is a directory under `measurements/`. Include the following
for each view.

- **What was photographed.** The shuttle or run, the die, and the macro's cell
  name with the SHA-256 of the GDS it was built from, which is the hash
  `layout/pdk-drc.jsonl` records for the same file.
- **The photograph**, as shot, and any processed image derived from it.
- **The illumination and viewing setup.** Where the light comes from
  (elevation and azimuth from the normal, or ring illumination), the
  illuminant, the exposure, and the camera's aperture or numerical aperture,
  so the view can be written as the model's `View` and predicted for.
- **What replays the score.** The capture file given to `chip-art score`, which
  states the view, the encoding and the white reference, and the result JSON it
  wrote. The result holds the corners of the macro outline in the photograph,
  the sampling thresholds, and the SHA-256 of the photograph and of the swatch
  build report that maps tiles to regions. If the white reference was read from
  a separate photograph, commit that one too.
- **The score.** For T6, report the count from that result. For T7,
  identify each grating tile by its entry in `key` in the swatch build JSON.
  Report both wavelengths and their difference for each view, or the
  reason a comparison is unusable.

### T6 counting colours

Only the gf180mcuD swatch can score T6. Its build report,
`art/swatch/build/gf180_chip_art__swatch.json`, fixes the samples before any
photograph is taken: one per tile, in increasing key index, non-gratings
included. Each sample is the central 60% of the tile's width and height,
located in the photograph from the four corners of the macro outline. Those
corners are the only positions read from the picture, and the result records
them.

An artwork has no such key. Where its sample regions are drawn can change the
count, from six to one on the same picture, so an artwork photograph does not
score T6. Adding one needs a decision record that fixes its regions from the
design, and a scorer that applies them. A T6 result therefore says what the
process can show, not that a delivered artwork shows six colours.

Use the default rule in [`score.py`](../src/gf180_chip_art/score.py)
(`DEFAULT_RULE`, `count_distinct`). Order matters because the first sample in
each group fixes its colour.

Exclude undersampled, clipped and too-dark samples as defined in
[Scoring a photograph](../README.md#scoring-a-photograph). Compare the
remaining white-balanced colours by Euclidean distance in CIE 1976 u′v′.
A sample joins the first group whose first sample is **less than 0.04**
away. If none qualifies, start a new group. Count every group, including
singletons. A colour can count here even if it has no dominant wavelength.

### T7 comparing gratings

T7 covers 84 of the 87 line-grating tiles in the gf180mcuD swatch. Exactly
three are left out, by key index: 115, 116 and 117
(`M1 grating 0.7 um`, `1.0 um` and `1.3 um over field / M3 tone`). Each of
them draws its Metal1 grating under solid Metal3 that covers the whole tile.
The metal is opaque, so no light from the grating reaches the camera and the
model has no usable wavelength for it in any view. No other tile may be left
out because it lacks a usable pair. `tests/test_score.py` checks that these
three are the only hidden gratings and that the model gives each of the other
84 a usable wavelength in at least one view.

For each of the 84 tiles, use the
[`chip-art score` method](../README.md#scoring-a-photograph) on both the
photograph and the model prediction. Convert white-balanced linear sRGB
to CIE 1931 xy and use `score.wavelength` from D65 on the 400–660 nm
spectral locus. The design helper `optics.dominant_wavelength` can assign
wavelengths to neutrals and purples that this comparison cannot use.

Compare each usable pair at full precision. Any absolute error over 15 nm
misses the stretch, regardless of the average. If either side is unusable,
keep the tile and its reasons with `within_15nm: null`. That view supplies
no evidence of agreement for the tile. Additional recorded views may
supply missing pairs, always matching the prediction to the photographed
view. The result stays incomplete if any of the 84 tiles still lacks a
usable pair and no comparison has failed. Meeting the stretch requires a
usable pair for all 84 and every usable comparison within 15 nm.

## DRC coverage

"Clean" in T1 and in DR-0001 through DR-0005 means zero artwork violations
after the stated control adjustments and no unexpected control findings.
[`drc-coverage.json`](drc-coverage.json) records the limits of that result
for all 22 macros.

- For each process, `deck_scope` gives the manual revision, sections
  covered in part by each deck and known gaps relevant to the artwork.
- For each deck, the record gives the file hashes, arguments, rules common
  to all its reports, rules listed only on a finding and reasons for skips.
- For each macro, it gives the GDS hash, adjusted verdict, layers present,
  layers with no rule or only enumerated by the deck, and the number and
  digest of the rules each report lists.

`scripts/drc_coverage.py` combines the reports and installed decks with the
[manual comparisons](drc-scope.yaml). Each section lists examples, with
coverage limited to the rules recorded below it in the process entry.
A source scan alone cannot find a rule missing from the code. CI job
`pdk-drc` checks that every deck has a mapping, every example appears in
every report of that deck and the record matches a fresh run. A change to
the PDK commit, deck files or arguments requires reviewing the mapping
again, even when regenerating the record.

The ledger `layout/pdk-drc.jsonl` records the GDS hash, PDK commit, KLayout
version, deck path and counts. The coverage record repeats the GDS hash and
verdict and adds the deck hashes, under the same PDK commit.

### gf180mcuD manual scope

All 15 macros passed `gf180mcu.drc`, variant D, after the T1 adjustment.
The deck checks parts of the
[GF180MCU Design Manual](https://github.com/google/gf180mcu-pdk/tree/de3240d7529a6970437ac3344820aaae7839f215/docs/physical_verification/design_manual)
in §§3–4 and 7 for layers, grid, angles and layout rules,
including ordinary metals, vias and MetalTop (§§7.13–7.15). It also checks
parts of §§8–13 (antenna, circuit under pad, devices, SRAM, guard ring and
dummy fill) and §14.6.3 (slots).

- **Fill.** The deck checks PMNDMY size (`DE.2`), dummy-metal spacing
  (`DM.2b`, 0.98 µm) and separation from PMNDMY (`DM.8`).
  [Appendix B](https://github.com/google/gf180mcu-pdk/blob/de3240d7529a6970437ac3344820aaae7839f215/docs/physical_verification/design_manual/tables_clear/70_not_coded_rules_187.csv)
  lists the need for an exclusion (`DE.1`), the 1.2 µm layout spacing
  (`DM.2a`), avoiding repeated patterns on adjacent layers (`DM.9`) and
  same-layer offsets (`DM.10`) as uncoded. The
  [pinned dummy-metal code](https://github.com/fossi-foundation/globalfoundries-pdk-libs-gf180mcu_fd_pv/blob/2ff7c8a254e783931ca9a8631da9e53a389aa943/klayout/drc/rule_decks/dummy_metal.rb)
  also omits `DM.1` and `DM.4`–`DM.7`. Review §13.3 on the filled die.
- **Slots.** [§14.6.3](https://github.com/google/gf180mcu-pdk/blob/de3240d7529a6970437ac3344820aaae7839f215/docs/physical_verification/design_manual/tables_clear/68_ESD8_Metal_Slotting_183.csv)
  calls for staggering multiple slots across a line (`MSLOT.6`, listed as
  14.7.3.6 in Appendix B). The [slot deck](https://github.com/fossi-foundation/globalfoundries-pdk-libs-gf180mcu_fd_pv/blob/2ff7c8a254e783931ca9a8631da9e53a389aa943/klayout/drc/rule_decks/mslot.rb)
  omits that check and the `MSLOT.10` restriction on marks over holes.
  It tests only the minimum spacing in `MSLOT.4`.
  Its slot geometry checks use mark layers. The generator's `slot()`
  cuts a regular grid directly into metal. All 15 build reports show zero
  cuts. A future slotted design needs a separate review of these limits.
- **Placement.** The [§12.4 guard-ring rules](https://github.com/google/gf180mcu-pdk/blob/de3240d7529a6970437ac3344820aaae7839f215/docs/physical_verification/design_manual/tables_clear/50_GUARD_RING_MK_134.csv)
  include `GR.2` spacing, which runs, and `GR.5` solder-bump die-edge
  spacing, which the deck omits. [§14.6.2](https://github.com/google/gf180mcu-pdk/blob/de3240d7529a6970437ac3344820aaae7839f215/docs/physical_verification/design_manual/drm_14_6_2.rst)
  gives 300 µm metal clearance from the die corner and 45° turns away
  within 400 µm. The deck does not test those guidelines. T5 measures
  size only. Check the actual die corner and the run's placement conditions
  before using the corner-cell space.

### IHP manual scope

All five IHP macros passed after the global minimum-density comparisons
in [DR-0002](decision-records/DR-0002-ihp-processes.md). Section numbers
come from the [SG13G2 Layout Rules](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13g2/libs.doc/doc/SG13G2_os_layout_rules.pdf)
(rev. 0.4) and [SG13CMOS5L Layout Rules](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.doc/doc/SG13CMOS5L_os_layout_rules.pdf)
(rev. 0.1). For example, both main decks include `5_16_metal1.drc`, but
Metal1 is §5.14 in the CMOS5L manual.

| Deck | Checks relevant to the artwork | SG13G2 sections | SG13CMOS5L sections |
|---|---|---|---|
| Main | Layer table, grid, forbidden layers, metal width and spacing, filler, pads, seal and slit exceptions | 2–3, 5.16–5.18, 5.22–5.23, 5.25–5.26, 6.9–6.10, 7.3 | 2–3, 5.14–5.16, 5.20–5.21, 6.4–6.5, 7.3 |
| Maximal | Metal area and enclosure, filler dimensions, seal geometry and slit dimensions | 5, 6.10, 7.3 | 3.1 (also checks grid), 5, 6.5, 7.3 |
| Density | Active, poly, metal, filler windows and slit density | 5.6, 5.9, 5.16–5.18, 5.22, 5.25, 7.3 | 5.4, 5.7, 5.14–5.16, 5.20, 7.3 |
| Antenna | Gate-related ratios, with no gates in these macros | 7.1 | 7.1 |

The filler sections (§5.18 note 2 on G2, §5.16 note 2 on CMOS5L) put fill
generation before tapeout. The decks measure what is drawn. They cannot
establish that the die's filler will honour a marker, meet density after
placement or clear the seal. Both manuals exempt NoMetFiller from §3.1
grid and angle checks, although the CMOS5L maximal deck checks its grid.
Neither macro suite exercises `Seal.l` without a ring. The G2 manual covers
backside etch in §9. CMOS5L also reports LBE rules but has no equivalent
chapter in this revision.

### sky130A manual scope

Both macros passed without any control subtraction. The [deck header](https://github.com/fossi-foundation/mpw_precheck/blob/86b7362dacd931bf1fd957c84501bfbe7955fa7c/checks/tech-files/sky130A_mr.drc#L1-L3)
cites Layers and Periphery in the [SKY130 Process Design Rules](https://github.com/google/skywater-pdk/tree/7198cf647113f56041e02abf3eb623692820c5e1/docs/rules).
It uses selected layer definitions and checks front-end geometry, local
interconnect, Al metals, vias and grid. The separate antenna, WLCSP and
high-voltage methodology chapters are outside this qualification.

The [Periphery rules](https://github.com/google/skywater-pdk/blob/7198cf647113f56041e02abf3eb623692820c5e1/docs/rules/periphery-rules.rst)
include `x.22` on floating interconnects. Its [`RC` flag](https://github.com/google/skywater-pdk/blob/7198cf647113f56041e02abf3eb623692820c5e1/docs/rules/periphery/periphery.csv)
means required at IP level and recommended at chip level. With
`floating_met=false` these passes establish neither compliance with that
rule nor an exemption. The integrator must resolve it for the intended
run. The deck also omits the
`m2.3c` floating-metal spacing recommendation, pattern density (including
`m1.pd.1` through `m4.pd.1`) and checks on the boundary and fill blocks.
Cu slotting does not run in the Al flow. The `mN_angle` rules flag outside
corners sharper than 45°. The generator enforces the 45° steps in `x.3a`
on metal edges ([DR-0004](decision-records/DR-0004-sky130-process.md)).

### Interpreting the reports

**Rules listed only on a finding.** The decks evaluate these on every macro but
name them in a report only when they fail, so their absence is a pass and not a
skipped check. Two macros' reports of one deck may differ in these rules and in
no others.

| Process | Rules | What they limit |
|---|---|---|
| gf180mcuD | `DCF.1b`, `PL.8`, `M1.4` to `M5.4`, `MT.3` | Minimum coverage over the die: eight of the nine rules T1 adjusts by the control. The ninth, `DCF.1a`, is always listed |
| gf180mcuD | `DCF.1d`, `DBU` | Active coverage over 70%; a database unit other than 0.001 µm |
| SG13G2, SG13CMOS5L | `AFil.g`, `GFil.g`, `M*.j`, `TM*.c` | Minimum density over the die: the rules DR-0002 adjusts by the control |
| SG13G2, SG13CMOS5L | `AFil.g1`, `M*.k`, `TM*.d`, `LBE.i` | Maximum density over the die |
| SG13G2, SG13CMOS5L | `AFil.g2`, `AFil.g3`, `M*Fil.h`, `M*Fil.k` | Density in any 800 × 800 µm window |
| SG13G2, SG13CMOS5L | `DEN.BND.1` to `DEN.BND.3` | Several or conflicting die boundaries |
| SG13G2 | `MIM.gR` | Total MIM area |

**Rules that did not run.** Only the sky130A floating-metal rules concern a
shape a macro draws. The rest are for structures the macros do not have.

| Process | Rules | Why they did not run |
|---|---|---|
| gf180mcuD | `MT30.*` | For a 30 kÅ top metal. Variant D has 11 kÅ |
| gf180mcuD | `MIM.*` and the antenna rules ending `MIMA` | For MIM option A. Variant D uses option B |
| gf180mcuD | `ANT.16_*_ANT.7`, `ANT.16_*_ANT.13`, `ANT.16_iii_ANT.14_MT_*`, `ANT.16_iii_ANT.15_V5_*` | For a sixth metal and its via. Variant D has five metals |
| SG13G2, SG13CMOS5L | `Seal.l` | Runs only when a seal ring is drawn |
| sky130A | `ct.3*`, `via.3*`, `via2.3*`, `via4.3*` | Seal-ring vias. The `seal` switch is off |
| sky130A | `m1.x` to `m5.x` | Floating metal. The `floating_met` switch is off because artwork metal floats by design |

**Boundary and fill layers.** Every drawn metal has rules. On gf180mcuD the
boundary and PMNDMY do too. The other processes check less:

- **SG13G2.** No rule that ran on these macros checks NoMetFiller (160/0).
- **SG13CMOS5L.** One rule that ran checks NoMetFiller, and only for its grid:
  `OffGrid.NoMetFiller` in the maximal deck. The owl has the Metal2 and Metal3
  nofill markers (10/23 and 30/23) instead, which the decks check for acute
  angles and grid.
- **Both IHP processes.** When a layout has a seal ring, `Seal.l` checks every
  layer in the deck's layer list, NoMetFiller included, for shapes outside it.
  The macros have no seal ring, so that check falls to the integrating die.
- **sky130A.** The deck leaves the boundary (235/4) and the six fill blocks
  (67/98 to 72/98) unchecked.

The repository's own tests compare those shapes with the macro's outline. The
layer lists and the list of rules written only on a finding come from a scan of
the deck source, which is a heuristic: it finds uses of a layer's variable,
lookups by name and outputs that depend on a measured ratio, count or area, but
does not follow the code. `tests/test_ihp_pdk_facts.py` runs the IHP decks to
confirm the NoMetFiller cases, and the SG13CMOS5L density deck to confirm that
Metal2 is listed below its minimum and above its maximum but not between them.

## Row notes

- **T1.** The empty control has the macro's outline and boundary layers and
  nothing else. Which rules are subtracted, and why only those, is decision
  D1 of [DR-0001](decision-records/DR-0001-target-spec.md).
- **T4.** PMNDMY is one box over the whole macro, except in the five macros
  built with a keep-out staircase: the four bevelled-corner variants
  (`owl_166`, `wafer_space_171`, `wafer_space_v2_171`, `deepai_166`) and the
  triangular `corner_swatch`.
- **T5.** The row scores the macro's size. Whether the macro fits a given
  corner is for the integrating die's placement and DRC to show, as decision D4
  of [DR-0001](decision-records/DR-0001-target-spec.md) says.
  The committed `owl_166` measures 166 × 122 µm and has a bevelled
  corner. T5 scores only the 140, 200 and 300 µm sizes. Both stretch sizes are
  committed. They stay a stretch because they spend core area.
