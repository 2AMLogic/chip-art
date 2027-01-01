# Work Log

Chronological record of completed work in this repository, maintained by the Guide role.

Entries are grouped by date, newest first. Each entry references the merged PR or closed issue.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

## Archives

## Entries

### 2026-12-31

- **PR #97**: refactor: share the sRGB transfer functions across optics and swatch scoring
- **Issue #93** (closed): Share the sRGB transfer functions across optics and swatch scoring
- **PR #95**: feat: reserve Metal2 and Metal3 from dummy fill on the SG13CMOS5L owl
- **Issue #94** (closed): Give the SG13CMOS5L owl a fill keep-out with the per-metal nofill layers

### 2026-12-30

- **PR #90**: refactor: remove unused halftone and pixel paths from compose
- **PR #91**: test: derive T3 swatch rebuilds from the shipped processes
- **Issue #82** (closed): Remove the unused inverse_luma halftone source and unread compose() plumbing
- **Issue #86** (closed): Derive T3 swatch rebuilds from the shipped process descriptions

### 2026-12-29

- **PR #89**: Process description: copper, a film above the nitride, and 'none' for absent rules
- **Issue #88** (closed): Process description: copper reflector, film above the nitride, and a way to say a rule does not exist

- **PR #85**: Score a photograph of the calibration swatch, proven on simulated photographs
- **Issue #77** (closed): Compare the grating brightness model with a rigorous electromagnetic solver
- **Issue #84** (closed): Write the tool that scores a photograph of the calibration swatch, and prove it on simulated photographs

### 2026-12-28

- **PR #83**: Benchmark the grating brightness model with rigorous coupled-wave analysis
- **PR #80**: feat: calibration swatches for SG13G2, SG13CMOS5L and sky130A
- **PR #81**: fix: hold a polygon's wide part to the wide spacing beside its thin arm or notch
- **PR #76**: feat: qualify chip artwork on SkyWater sky130A
- **Issue #78** (closed): Build calibration swatches for SG13G2, SG13CMOS5L and sky130A
- **Issue #79** (closed): Catch wide-metal spacing next to thin protrusions and notches before the PDK deck does
- **Issue #70** (closed): Add the sky130 process description and a DRC-clean macro

### 2026-12-27

- **PR #75**: feat: forbidden layers, the owl on Tiny Tapeout's CMOS5L layers, covering metal in previews
- **PR #73**: feat: qualify chip artwork on SG13G2 and SG13CMOS5L
- **PR #72**: process: make the process a data object, loadable by name or path (gf180mcuD first)
- **PR #71**: docs: rename the project to chip-art
- **Issue #69** (closed): Forbidden layers, the owl on Tiny Tapeout's CMOS5L allowlist, and covering metal in the preview
- **Issue #68** (closed): Add SG13G2 and SG13CMOS5L process descriptions, DRC-clean macros and the spec decision record
- **Issue #67** (closed): Make the process a data object, loadable by name or path (gf180mcuD first)

### 2026-12-26

- **PR #66**: scripts: share GDS discovery and hashing between the DRC checker and the area measurement
- **PR #64**: compose: remove the untested auto ink mode, refuse specs that still use it
- **PR #63**: layout: delete the unread klt pin file, keep its verified commit as a README sentence
- **Issue #65** (closed): Share GDS discovery and hashing between offline DRC checks and area measurement
- **Issue #55** (closed): Remove the unused per-pixel 'auto' ink mode
- **Issue #62** (closed): Delete layout/toolchain.json and keep its verified klt commit as a README sentence
- **Issue #59** (closed): Remove the unread klt pin file layout/toolchain.json, which describes a check nothing performs

### 2026-12-25

- **PR #60**: fix(optics): correct the substrate absorption sign in the bright-field reflectance model
- **PR #57**: refactor: remove dead _drop_small and leftover import indirection
- **PR #58**: ci: catch uncommitted and orphaned macros in the rebuild check
- **Issue #53** (closed): Fix the substrate absorption sign in the bright-field reflectance model and test it independently
- **Issue #56** (closed): Remove the dead _drop_small helper and leftover import indirection in the generator
- **Issue #54** (closed): Make the macro rebuild check in CI catch uncommitted and orphaned macros

### 2026-12-24

- **PR #52**: refactor: remove the unused halftone offset option and design_view override
- **PR #50**: fix: remove dead helpers and the non-functional alpha halftone source
- **Issue #51** (closed): Remove the unused halftone 'offset' option and 'design_view' spec override
- **Issue #49** (closed): Remove dead helpers and the non-functional 'alpha' halftone source

### 2026-12-22

- **PR #46**: fix: bound and retry the KLayout download in the pdk-drc CI job
- **PR #47**: docs: write the roadmap
- **Issue #45** (closed): CI flake: KLayout download timed out in pdk-drc

### 2026-12-20

- **PR #42**: feat: record measured post-layout area per macro and cite it in README
- **Issue #40** (closed): Measure post-layout GDS area across all 15 DRC-clean macros and bind README Area status to committed record

### 2026-12-19

- **PR #39**: fix: keep every GDS record within a signed 16-bit length
- **Issue #37** (closed): Committed deepai_200 GDS carries an XY record above the 0x8000 length ceiling
- **PR #36**: test: gate committed macros against spec rows T2, T4 and T5
- **Issue #35** (closed): Gate committed macro build artifacts against spec rows T2, T4 and T5 in pytest and CI
- **PR #34**: docs: align the README Area definition with the netless LVS reading
- **Issue #32** (closed): README: the Area field's definition still requires an LVS match a netless macro cannot make
- **PR #31**: docs: advance design stage and record the netless LVS reading
- **Issue #25** (closed): Decide whether the committed DRC evidence advances Design stage, and reconcile the README prose with the field
- **PR #27**: docs: propose target spec and DR-0001 with a README table guard
- **PR #28**: feat(drc): compare live deck counts with the committed ledger
- **Issue #20** (closed): Draft spec/target-spec.md and DR-0001 (Status: proposed) from the README draft table, with a test condition per row
- **Issue #24** (closed): Cross-check the committed DRC ledger counts against the live pinned deck run in CI
- **PR #23**: feat(drc): record and verify pinned results for each macro
- **Issue #21** (closed): Record the PDK DRC verdict per committed macro and gate it in CI; bring the README macro list in line with art/

### 2026-12-17

- **PR #17**: Bump Repo Skills 0.28.1 -> 0.29.20

### 2026-12-15

- **PR #14**: fix(drc): subtract only the nine whole-die rules from the control
- **Issue #12** (closed): drc: restrict pdk_drc.py control subtraction to expected whole-die fill/coverage rules and add unit tests
- **PR #10**: docs: pin deepai provenance and record v2 literal-pitch wavelengths
- **Issue #8** (closed): docs: pin art/deepai/NOTICE provenance and record the v2 literal-pitch wavelengths
- **PR #7**: feat(art): add wafer_space_v2 (rainbow rocket + deep-ruby dies) and deepai corner artwork

### 2026-12-08

- **PR #5**: feat(corners): add tight-cropped bevel-safe owl_166 (+55%) and wafer_space_171 (+24%) variants
- **PR #4**: feat(corner-swatch): add triangular NE corner-marker calibration swatch macro

### 2026-12-07

- **PR #3**: feat: owl size variants, a reworked wafer.space logo, CIE dominant wavelength
- **PR #1**: fix(ci): run the PDK DRC job on Ubuntu 24.04
- **PR #2**: chore: install Repo Skills v0.28.1
