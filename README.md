# chip-art

Multi-layer chip artwork for gf180mcuD, IHP SG13G2 and IHP SG13CMOS5L, and
SkyWater sky130A.
Designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
flow.

It turns an image into a DRC-clean hard macro for a die, choosing for every
pixel among the three ways metal on a chip makes colour: **thin-film
interference** (which layer reflects, under how much glass), **halftones**
(how much of it), and **diffraction gratings** (lines near the wavelength of
light, whose colour depends on their pitch and on where the light comes
from). Strategies mix freely, pixel by pixel and layer by layer.

## Status

```
Area (measured, post-layout): 0.00225–0.249081 mm² (PR-boundary area, min–max over 22 macros; layout/area.json)
Design stage: layout-DRC-LVS-clean
```

<!-- The two fields above are a fixed-location summary a chip-level
     integrator reads without parsing the prose below, so the keys, their
     spelling, and their order do not change.

     Area (measured, post-layout): the as-built area of a DRC-clean layout
     that is LVS-matched wherever LVS applies, as a number with units, taken
     from this repo's own committed measurement. LVS is inapplicable only to
     a floating-metal macro with no nets, the reading decided in #25 and
     recorded below for layout-DRC-LVS-clean. A layout with a net is
     measured only with an LVS match against its own schematic.
     Never a target, a plan, or an estimate.

     What the line shows: the smallest and largest PR-boundary area
     over the committed macros, in mm², the die area each macro reserves.
     It is the readme_line of layout/area.json, the record that
     scripts/measure_area.py writes from each GDS with KLayout, binding
     every macro to the latest DRC record for its path, which must be clean,
     match its GDS's SHA-256 and match the CI toolchain pins. Change the
     line only by re-running that script: tests/test_committed_macros.py
     fails if the line, the record, the GDS files and the DRC ledger
     disagree.

     Design stage: exactly one token, from this ladder, in order —
     spec | schematic-sim | layout-DRC-LVS-clean | extracted-verified | silicon
     — describing what this repo has produced and recorded evidence for.

     The LVS half of layout-DRC-LVS-clean (decided in #25): LVS is
     inapplicable only to a floating-metal macro with no nets. Every committed
     macro here is one, so the rung is met by a clean verdict under the
     pinned PDK deck, recorded in layout/pdk-drc.jsonl and repeated by CI.
     No LVS comparison was performed. A macro with a net is not covered: it
     takes this rung only with an LVS match against its own schematic. -->

The table lists all 22 macros. For the 15 gf180mcuD cells, prepend
`gf180_chip_art__` to the name shown. The remaining rows give the full IHP
and sky130A cell names. Each GDS filename matches its top cell.

| Artwork | Macro name after the prefix | Size in µm, in the same order |
|---|---|---|
| Owl | `owl_140`, `owl_166`, `owl_200`, `owl_300` | 140 × 140, 166 × 122, 200 × 200, 300 × 300 |
| wafer.space | `wafer_space_140`, `wafer_space_171`, `wafer_space_200` | 140 × 140, 171 × 142, 200 × 200 |
| wafer.space v2 | `wafer_space_v2_140`, `wafer_space_v2_171`, `wafer_space_v2_200` | 140 × 140, 171 × 142, 200 × 200 |
| DeepAI | `deepai_140`, `deepai_166`, `deepai_200` | 140 × 140, 166 × 142, 200 × 200 |
| Calibration swatch | `swatch` | 296.8 × 248.8 |
| Calibration swatch (SG13G2) | `sg13g2_swatch` | 609 × 409 |
| Calibration swatch (SG13CMOS5L) | `sg13cmos5l_swatch` | 304.12 × 181.12 |
| Calibration swatch (sky130A) | `sky130A_swatch` | 296.8 × 176.8 |
| Corner swatch | `corner_swatch` | 176 × 176 |
| Metal steps (SG13G2) | `sg13g2_steps` | 105 × 40 |
| Metal steps (SG13CMOS5L) | `sg13cmos5l_steps` | 75 × 30 |
| Metal steps (sky130A) | `sky130A_steps` | 75 × 30 |
| Owl on Tiny Tapeout's SG13CMOS5L layers | `sg13cmos5l_owl` | 140 × 140 |

Every macro reserves its whole outline. The PR-boundary area ranges from
0.00225 mm² for `sg13cmos5l_steps` to 0.249081 mm² for `sg13g2_swatch`, which
is the largest because the generator's 5 µm spacing floor for TopMetal2 sets a
5 µm pixel and a 45 µm tile ([the calibration swatch](#the-calibration-swatch)). The
[area record](layout/area.json) holds it for each macro, bound to the clean
DRC record for the GDS's SHA-256. On `owl_166`, `deepai_166`,
`wafer_space_171`, `wafer_space_v2_171` and `corner_swatch` the PMNDMY
(152/5), which keeps the flow's dummy fill out, is a staircase that leaves
a corner open and so covers less than the boundary. That smaller figure is
the keep-out area, not the footprint: the die still reserves the whole
outline. On sky130A the two layers are 235/4 and the fill-block purpose
(98) on li1 and every metal, and the figure for the blocks is their union.
On `sg13cmos5l_owl`, the Metal2 and Metal3 keep-outs each cover 19,600 µm².
Their union is the 140 × 140 µm footprint.

All 15 gf180mcuD macros passed the PDK's own KLayout runset for variant D with zero
artwork-caused violations and zero unexpected findings on the empty control.
This runset covers slotting, wide-metal spacing and top-metal rules omitted
by the curated `klt drc --deck gf180mcu` check. CI checks the committed
[DRC ledger](layout/pdk-drc.jsonl) and reruns the PDK deck. On that evidence
the design stage is `layout-DRC-LVS-clean`: a clean result recorded for every
macro and repeated by CI.

The control has the same outline as the artwork. For gf180mcuD’s nine whole-die fill
and coverage rules (DCF.1a, DCF.1b, M1.4 to M5.4, MT.3, PL.8), only
counts above the control's count against the artwork. All other artwork
findings count in full, and any other rule firing on the control fails the
check. The five IHP layouts pass their own main, antenna, density and maximal
decks. Each IHP control trips only the global minimum-density rules for
that stack, listed in [DR-0002](spec/decision-records/DR-0002-ihp-processes.md).
The two sky130A layouts pass the PDK's whole magic-rules deck
(`sky130A_mr.drc`: front-end, back-end and off-grid groups on, the
floating-metal switch off because artwork metal floats by design), with
nothing on its control and no eligible whole-die rule: the deck has no
density or coverage rule. The switches are in
[DR-0004](spec/decision-records/DR-0004-sky130-process.md) and in the DRC
ledger. The [DRC coverage](spec/target-spec.md#drc-coverage) section maps each
deck to its design manual and lists gaps, including gf180mcuD slot staggering
and sky130A floating-interconnect rule `x.22`. The cells are floating metal
with no nets, so LVS has nothing to compare. No LVS comparison was performed.

**What is not here yet, on purpose:**

- **Nothing has been seen on silicon.** Every colour in this README is the
  optics model's prediction. The passivation stack over the top metal is not
  published for gf180mcuD, so bright-field colours especially are
  guesses. On sky130A the PDK cross section gives one 600 nm passivation
  film without its material, which the model takes as oxide; the polyimide
  above it is not modelled. The swatch exists to replace the guesses with
  photographs.
- **Front-end layers** (poly, active, silicide block) would add colours the
  back end cannot make. They need implant, well and density handling and
  their own DRC coverage first.
- **Gratings at any angle.** The gf180mcuD deck allows only 0, 45, 90 and 135
  degree edges and the generator keeps to them on every process, so a grating
  can face only four ways. Staircase approximations of other angles are a
  roadmap item.

## How it works

```
image ──► inks (nearest colour, CIE Lab) ──► a recipe per pixel
                                              │  layer → solid | halftone | grating | posts
                                              ▼
                     pixel-level cleanup (rank, gutter, close notches, break corner-kisses)
                                              ▼
       whole-feature rendering (dots/holes fully inside, gratings as full-width segments)
                                              ▼
            slotting (MSLOT.1) ► deck-equivalent checks ► GDS + LEF + .v + .lib + previews
```

- **Patterns** (`patterns.py`) are anchored to the global origin, so the same
  pattern in neighbouring pixels continues seamlessly. Every vertex lands on
  the 5 nm grid, every edge is at a legal angle, and diagonal gratings get
  square ends, so no acute corner reaches the region edge.
- **The legaliser** (`legalize.py`) works on pixel masks before anything
  becomes geometry. Pixels must be at least as large as the layer's width and
  space rules (it refuses otherwise). On each layer, patterns are ranked
  (solid, then halftone sheets, gratings, dots). A lower-ranked pattern
  leaves a wide-metal-spacing gutter wherever it meets a higher-ranked one.
  Diagonal corner-kisses are broken, and one-pixel notches in solids are
  closed. Each pattern then draws only whole features inside its pixels. A
  final pass checks width, space, wide-metal space, area, grid and angle the
  way the PDK deck does. The wide-metal space is asked of the edges the deck
  asks it of, which each description says per metal (`wide_rule`): on
  gf180mcuD Metal1 to Metal4 and on every sky130A and IHP metal that is the
  part of a polygon that is wide, so a thin arm or a notch elsewhere on the
  same polygon does not excuse the wide part beside a neighbour; on
  gf180mcuD Metal5 the deck drops a whole polygon that has a short edge, and
  so does the generator. The pass would remove anything left over and report
  it, but for committed artwork and for the randomized stress tests that
  count is zero. [tests/test_wide_spacing.py](tests/test_wide_spacing.py)
  holds the check to the pinned decks on those fixtures.
- **The optics model** (`optics.py`) gives bright field (a transfer-matrix
  thin-film stack over each reflector, averaged over thickness variation)
  and oblique / dark-field light (grating equation with per-order binary
  efficiency, whose brightness is checked against a rigorous solver in
  [Grating brightness against a rigorous solver](#grating-brightness-against-a-rigorous-solver)).
  Oblique views default to a 0.05 NA camera (a macro lens or
  stereo microscope); a wider aperture accepts a wider band from each
  grating and washes its colour toward white. **Colour-tuned gratings** take a colour instead of a pitch.
  The library finds the colour's dominant wavelength and solves
  `m·λ = p·sin θ·|cos(φ − ψ)|` for the spec's design view. It picks the
  lowest order the layer can draw and reports any other order that would
  also land in the visible band.

## The owl

`art/owl` is the Two AM Logic mark, built as a dual image. In bright field
it is pale metal on the grey field. Under light from 60° along +x, the flat
metal goes dark and the owl lights up in neon. The strokes are first-order
Metal1 gratings, tuned to cyan (0.566 µm), orange (0.673 µm) and red
(0.703 µm). The glow is a Metal2 dot lattice tuned to the same colours in
the second order, which the model predicts dimmer than the stroke in this view.
Its coverage follows the image's brightness, so it fades outward. With the
light turned to +y the strokes vanish and only the glow remains.

| bright field | oblique 60°, light along +x | oblique 60°, light along +y |
|---|---|---|
| ![](art/owl/build/gf180_chip_art__owl_200.preview-0.png) | ![](art/owl/build/gf180_chip_art__owl_200.preview-1.png) | ![](art/owl/build/gf180_chip_art__owl_200.preview-2.png) |

These are model predictions, auto-exposed for the oblique views (the gain is
in the build JSON). The owl is **not** under this repository's Apache
licence: see [`art/owl/NOTICE`](art/owl/NOTICE).

It comes in four sizes. **140 µm** is sized for a die corner: the PDK's
corner cell (`gf180mcu_fd_io__cor`) leaves a 144.7 µm square free on its
tightest layer. The template's own 143.25 µm logo uses the same space. Check
the placed macro with the die's own DRC and review the
[manual's 300 µm die-corner clearance](spec/target-spec.md#gf180mcud-manual-scope)
separately. The **166 × 122 µm** variant has a bevelled corner.
**200 and 300 µm** are for the core, if area remains.

### The owl on Tiny Tapeout's SG13CMOS5L layers

[`art/owl/sg13cmos5l.yaml`](art/owl/sg13cmos5l.yaml) builds the same mark
for IHP SG13CMOS5L as `sg13cmos5l_owl`, 140 × 140 µm. Its Metal2 strokes
are second-order gratings at 40 % duty because the generator's conservative
0.60 µm spacing leaves no first-order room for cyan or orange. Metal3 supplies
the third-order glow. The LEF obstructs only Metal2 and Metal3, leaving Metal1 and Metal4
available for the integrating design's cell rails and power straps.

**The whole footprint is reserved from dummy fill on Metal2 and Metal3.**
The GDS carries the PR boundary (189/0) and two markers, `Metal2.nofill`
(10/23) and `Metal3.nofill` (30/23). The pinned IHP fill macro subtracts
each marker from the fillable region on its metal. A test checks all five
drawn layers against Tiny Tapeout's allowlist and checks each marker against
its metal and the boundary. The legaliser removed no polygons, and the full
SG13CMOS5L DRC suite reported zero artwork-caused violations.
[Pinned IHP fill macro](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.tech/klayout/tech/macros/sg13cmos5l_filler_Metal.lym#L202-L218)
and [Tiny Tapeout allowlist](tests/data/tinytapeout_sg13cmos5l_valid_layers.yaml).

| bright field | oblique 60°, light along +x | oblique 60°, light along +y |
|---|---|---|
| ![](art/owl/build/sg13cmos5l_owl.preview-0.png) | ![](art/owl/build/sg13cmos5l_owl.preview-1.png) | ![](art/owl/build/sg13cmos5l_owl.preview-2.png) |
| ![](art/owl/build/sg13cmos5l_owl.preview-0.covered.png) | ![](art/owl/build/sg13cmos5l_owl.preview-1.covered.png) | ![](art/owl/build/sg13cmos5l_owl.preview-2.covered.png) |

The second row is the same owl **with covering metal**: the spec's `cover`
assumes the Tiny Tapeout template's vertical Metal4 power straps (2.1 µm
wide every 50 µm, `FP_PDN_VWIDTH` and `FP_PDN_VPITCH`) laid over the art.
They show as pale flat metal in bright field and go dark under oblique
light, hiding the strokes they cross. Every one of these pictures is the
optics model's **prediction**; the straps are an assumption about the die,
recorded in the build JSON beside each covered preview, not something the
build draws and not a measurement.

## The wafer.space logo

`art/wafer_space` reworks the template's black-and-white die logo.
[`make_source.py`](art/wafer_space/make_source.py) segments the template
image into parts and paints each a key colour. It finds the rocket and its
porthole, fits a circle to the planet to separate the ring from the orbit
the drawing joins it to, and gives each wafer tile the hue of the white die
it surrounds. The spec then gives every part its own strategy:

- **The wafer is a spectrum.** Each of the nine tiles is a Metal1 grating
  tuned to its own wavelength, 445 to 610 nm, so under oblique light the
  wafer reads violet to red. The dies inside the tiles are solid Metal5,
  mirror-bright under a normal microscope.
- The rocket is orange-red, the ring blue and the orbit gold, each a tuned
  Metal1 grating. The porthole is a Metal5 mirror.
- **The planet glows:** a Metal2 dot lattice tuned to the ring's blue in the
  second order, with coverage following a radial fade.
- **The stars are 2-D post lattices,** so they light from +x and +y alike.

| bright field | oblique 60°, light along +x | oblique 60°, light along +y |
|---|---|---|
| ![](art/wafer_space/build/gf180_chip_art__wafer_space_200.preview-0.png) | ![](art/wafer_space/build/gf180_chip_art__wafer_space_200.preview-1.png) | ![](art/wafer_space/build/gf180_chip_art__wafer_space_200.preview-2.png) |

The 140 µm version is sized for the corner that holds the template's 143.25 µm
logo.
The wafer.space name and logo are wafer.space's marks: see
[`art/wafer_space/NOTICE`](art/wafer_space/NOTICE).

## Grating brightness against a rigorous solver

The dark-field preview scores a line grating with a thin-grating formula:
order `m` carries `(sin(πmd) / πm)²` of the light for a line duty `d`, times
the reflectance of bulk aluminium. The owl's lines are 0.55 µm (gf180mcuD) or
0.49 µm (SG13CMOS5L) of buried aluminium, as thick as a visible wavelength, so
[`scripts/rcwa_benchmark.py`](scripts/rcwa_benchmark.py) checks that formula
against rigorous coupled-wave analysis (RCWA), which solves Maxwell's
equations in the whole stack. The committed results are
[`optics/grating_rcwa.json`](optics/grating_rcwa.json); everything in them is
a **prediction**, not a measurement.

The solver is [`scripts/rcwa1d.py`](scripts/rcwa1d.py), a 1D RCWA written
for this check and cross-checked on every case against the open-source
solver [grcwa](https://github.com/weiliangjinca/grcwa) 0.1.3 (GPL-3.0, a
research dependency nothing else imports). The two agree to the printed
digits; grcwa's own p-polarised result drifts with the harmonic cutoff on the
full stacks, so its history is kept as evidence and `rcwa1d`'s is used.
Three checks gate the data, and [`tests/test_rcwa_benchmark.py`](tests/test_rcwa_benchmark.py)
fails if any is not met: a uniform-metal control at normal incidence
reproduces `optics.reflectance()` to 3e-15 (tolerance 1e-6; the wrong
absorption sign is off by 0.52), a lossless dielectric grating conserves
energy to 1e-14, and the final refinement of the harmonic ladder (160 → 200
harmonics) moves every reported efficiency by at most 1.7e-5 (tolerance 1e-4).

**What was run.** The six committed owl strokes (cyan, orange, eyes on each
stack) with their on-grid geometry, light at 60° along +x, collection along
the normal, at each order's normal-exit wavelength, for s and p input
polarisation, plus a duty sweep at 30, 40, 50 and 60 % (geometries the grid
changes or the process rules forbid are flagged). On gf180mcuD only the first
order is in the 380–780 nm band; on SG13CMOS5L the strokes work in the second
order, and orange and eyes also send a third order to the normal at 390 and
403 nm. The first order there leaves at 980 nm or longer and is omitted.

**How far off the thin-grating formula is.** Efficiencies below are relative
to the incident power, before the preview's exposure and display mapping:

| Stack | Ink | Orders | Thin formula | RCWA s | RCWA p | RCWA unpolarised |
|---|---|---|---|---|---|---|
| gf180mcuD Metal1, 50 % | cyan | 1 | 0.094 | 0.015 | 0.168 | 0.092 |
| | orange | 1 | 0.093 | 0.115 | 0.108 | 0.112 |
| | eyes | 1 | 0.093 | 0.196 | 0.075 | 0.135 |
| SG13CMOS5L Metal2, 40 % | cyan | 2 | 0.008 | 0.054 | 0.016 | 0.035 |
| | orange | 2, 3 | 0.012 | 0.017 | 0.036 | 0.027 |
| | eyes | 2, 3 | 0.012 | 0.037 | 0.012 | 0.025 |

(For the two-order rows the thin-formula and unpolarised columns sum the
orders.) The absolute differences run from −0.08 to +0.10 on gf180mcuD and
from −0.005 to +0.045 on SG13CMOS5L. The ratio RCWA / thin formula spans 0.16
to 6.4 across the cases, so it is not one correction factor. The formula's
blind spots are polarisation and pitch: cyan on gf180mcuD sends 11 times more
to the camera under p than under s light, while eyes sends 2.6 times more
under s; and the formula's zeros are not real. At exactly half duty it gives
0 for the second order, where the solver gives 0.013 (s) and 0.003 (p) on
SG13CMOS5L cyan, a geometry the generator's 0.6 µm spacing floor for that
stack rules out. The duty sweep moves the first-order gf180mcuD cyan stroke from 0.004 to 0.103 under
s light as its line grows from 0.23 to 0.34 µm (the widest is one the 0.23 µm
spacing rule forbids), and eyes from 0.196 down to 0.069 over the same range:
a dependence on line width the formula does not have.

**Does the brightness order change?** On one basis for both models — the
photopic weight `Σ S(λₘ)·ȳ(λₘ)·ηₘ` of the in-band orders under the preview's
5600 K source, before exposure or display mapping — the ranking is:

| Stack | Thin formula | RCWA, unpolarised light | RCWA, s light | RCWA, p light |
|---|---|---|---|---|
| gf180mcuD | orange, eyes, cyan | orange, eyes, cyan | eyes, orange, cyan | orange, eyes, cyan |
| SG13CMOS5L | orange, eyes, cyan | orange, eyes, cyan | eyes, cyan, orange | orange, cyan, eyes |

Under unpolarised light the thin formula ranks the three inks correctly on
both stacks, and no pair is within the tie tolerance (1e-4 in efficiency
propagated through the weights). Under polarised light it does not: s light
puts eyes first on both stacks (and orange last on SG13CMOS5L), p light puts
eyes last on SG13CMOS5L. The formula's picture of three nearly equal strokes
is also wrong: under unpolarised light the solver puts cyan at a fifth of
orange on gf180mcuD and at half on SG13CMOS5L.

**Proposal, not a change.** The grating equation still fixes the colour of
each stroke, and the thin formula keeps the preview's hue right; what it
cannot tell is how bright a stroke is relative to its neighbours. If that
matters before silicon is photographed, the smallest honest correction is a
six-number table: scale each committed stroke's preview by the solver's
unpolarised efficiency for its ink and stack (the last column of the first
table) instead of the thin formula, and state that polarised illumination
reorders the strokes. A closed-form replacement for the formula is not
supported by this data. The generator and the committed artwork are
unchanged, and both models remain predictions until the swatch is measured.

## The calibration swatch

`art/swatch` holds one tile per catalogue recipe: every metal as an
interference tone, the top metal's halftones over each tone, line gratings on
the finest and the top metal at four orientations across the visible band,
2-D post lattices, and gratings over tones. The tile key is in the build JSON.
Photographed on a real die under each view, it turns the model's guesses into
measured colours per recipe.

There is one per process, and each is built for its process's own rules:
`gf180_chip_art__swatch` (296.8 × 248.8 µm), `sg13g2_swatch` (609 × 409 µm),
`sg13cmos5l_swatch` (304.12 × 181.12 µm) and `sky130A_swatch`
(296.8 × 176.8 µm). The catalogue is the same set of families on every
process, with every pitch on a 0.1 µm lattice that starts where the
generator's limits for the layer let the pattern draw (1.3 µm for SG13G2's
Metal1, whose 0.6 µm spacing floor leaves no finer grating; 0.3 µm for
sky130A's met1 and met2), and with gratings only up to the longest pitch the swatch's views still show in colour
(2.7 µm: the third order at the edge of the visible band from 60° oblique
light), so a coarse top metal contributes tones and halftones but no
grating tiles. A halftone tile is named for the coverage it draws, which a
wide space can cap below the level asked for (`TM2 41% over field` on SG13G2).

The pixel is the largest minimum width or space of the stack (0.8 µm on
gf180mcuD, where the swatch's default is finer than any rule needs; 5 µm on
SG13G2; 1.64 µm on SG13CMOS5L; 1.6 µm on sky130A) and the tile holds three
periods of the catalogue's coarsest recipe, the top metal's halftone screen
(19.2 µm on gf180mcuD and sky130A, 19.68 µm on SG13CMOS5L and 45 µm on
SG13G2, whose TopMetal2 screen is 14 µm). That is why `sg13g2_swatch` is the
largest macro in the repository: TopMetal2's 2 µm lines and 5 µm spaces need
both the coarse pixel and the large tile, and its 90 tiles at a 50 µm pitch
cover 0.249 mm². Every tile of the three newer swatches draws every layer of
its recipe; the gf180mcuD swatch keeps one tile its committed geometry has
always left blank (`Metal1 posts 0.60 um`, whose dots cannot meet Metal1's
minimum area), and a test holds each to that.

### Scoring a photograph

`chip-art score` reads a photograph of one of the four rectangular swatches and
compares each line-grating tile, mixed recipes included, with the optics model
for the same recipe and view. The result is a per-tile diagnostic. To assess
[T6 or T7](spec/target-spec.md#silicon-rows) on gf180mcuD, commit the silicon
photograph, its viewing setup and the results under `measurements/`. A
simulation cannot supply that evidence.

```sh
chip-art score photo.png art/swatch/build/gf180_chip_art__swatch.json \
  --corners 98,117 1274,59 1344,1091 56,1020 \
  --capture capture.yaml -o result.json
```

`--corners` gives the four corners of the **macro outline** (not of the tile
grid) in image pixels, x right and y down, (0, 0) at the outer corner of the
first pixel. Their order is the design's top-left, top-right, bottom-right,
bottom-left, where design top-left is tile 0. Mirrored or crossed orders are
refused. A rotated order cannot be detected, so check `sample_centre_px` in the
result. Lens distortion is not corrected.

`capture.yaml` states the whole setup:

```yaml
provenance: photograph          # or simulated
view: {mode: oblique, elevation: 60, azimuth: 0}   # or ring: true; or mode: brightfield
na: 0.05                        # numerical aperture of the camera
illuminant: {type: planckian, kelvin: 5600}        # 2500 to 7500 K
exposure: {time_s: 0.5, iso: 100, f_number: 8}
encoding: srgb                  # or linear
white_reference: {rgb: [228, 225, 219]}            # or region: [x0, y0, x1, y1]
```

- **View.** Elevation is from the normal. Azimuth is in the macro's frame,
  0 = +x (towards the design's right edge), not in the photograph's.
- **Exposure.** Record `time_s` for a photograph or `simulated_gain` for a
  simulation. Include `iso` and `f_number` when known. These settings must be
  positive finite numbers.
- **Camera input.** Supply a PNG, JPEG or TIFF with three 8-bit channels and
  sRGB primaries, encoded as sRGB or linear RGB. Use an upright image with
  fixed white balance and no picture style or tone curve. The scorer checks
  the source bit depth, embedded colour profile and EXIF orientation.
- **White reference.** A neutral, spectrally flat card under the same lamp,
  either as a region of the photograph or as its RGB from a separate shot with
  the same white balance. Its exposure may differ.
- **Colour basis.** Image and model are both taken as linear sRGB with negative
  channels clipped, divided by the white reference (which puts white at D65),
  and converted to CIE xy. For T7, `score.wavelength` finds the dominant
  wavelength of each from D65 between 400 and 660 nm. Exposure drops out of
  the comparison.
- **Illuminants.** Only a Planckian source is modelled. LEDs and measured
  spectra are refused, as is a missing field or a clipped or dark white
  reference: no result is written.
- **Unusable gratings** keep their reasons and a null `within_15nm`. The
  scorer samples the central 60% of the tile's width and height. It reports
  `undersampled` for fewer than 25 pixels in that rectangle,
  `clipped` if at least 1% of those pixels reach full
  scale in any channel, or `too_dark` if the brightest mean linear channel
  is below 0.02. Wavelengths are also unusable for `low_purity` (under 0.15),
  `non_spectral` (a purple) or `gamut_primary` (two channels at most 3% of
  the third). Predictions can report the `model_` forms of these last three
  or `model_no_light` (predicted luminance below 10⁻⁶).
- **T7** compares each grating individually. Any error over 15 nm misses the
  stretch. A null comparison leaves that tile unverified in that view. To
  meet T7, 84 of the 87 gf180mcuD gratings each need a usable pair in at least
  one recorded view, and every usable pair must be within 15 nm. Only tiles
  115, 116 and 117 (the mixed recipes) are left out: solid Metal3 hides their
  Metal1 gratings, so no view can show them.
- **T6** counts colours in one oblique view of the gf180mcuD swatch. An artwork
  has no tile key to fix its sample regions, so it cannot score T6. Skip
  undersampled, clipped and too-dark tiles. In index order, each remaining tile joins the first group
  whose first tile is less than 0.04 away in CIE 1976 u′v′ (Euclidean distance).
  Otherwise it starts a new group. Count even singletons. The result records
  the rule used. The legacy JSON field `distinct_colours.provisional` is
  true when the rule matches the default. Only that default applies to T6. Use
  `--distinct-metric`, `--distinct-distance`, `--distinct-min-tiles` or
  `--distinct-rule FILE` to explore other rules.

### What simulated photographs show

**Everything in this section is simulated.** `photosim.py` paints each tile the
model's colour, then applies perspective, exposure, white balance, Gaussian
blur and seeded Gaussian noise. `python3 scripts/score_sweep.py` (about 8
minutes) repeats the sweep over the four swatches at azimuths 0° and 45°,
elevation 60°, 5600 K and NA 0.05. The baseline is 1400 px wide, with 1 px blur,
noise 0.003 (of linear full scale) and the brightest tile channel at 80%.

*Error* is the absolute difference between the image wavelength and the model
for what was **really** photographed. *Scored over* counts tiles whose
difference from the model for the **stated** setup exceeds 15 nm. Both counts
use full precision. The 480 tile-views cover every grating tile at both azimuths.

| Simulated condition | Usable tile-views | Max error nm | Error over 15 nm | Scored over |
|---|---|---|---|---|
| baseline | 156 | 2.0 | 0 | 0 |
| exposure ×0.1, ×0.25, ×0.5 | 116, 128, 138 | 2.9 | 0 | 0 |
| exposure ×1.5, ×3 | 142, 62 | 2.6 | 0 | 0 |
| blur σ 3, 6, 10 px | 156 | 2.0 | 0 | 0 |
| noise σ 0.01 | 156 | 3.9 | 0 | 0 |
| noise σ 0.03 | 166 | 15.1 | 1 | 1 |
| noise σ 0.1 | 138 | 17.8 | 5 | 5 |
| image 700, 350, 200 px wide | 156 | 3.5 | 0 | 0 |
| camera white balance gains 1.3, 1, 0.7, card agreeing | 142 | 2.3 | 0 | 0 |
| white card wrong by ±5%, ±10%, ±20% in red and blue | 156 | 3.8 | 0 | 0 |
| corners off by up to 4, 10, 20 px | 156 | 2.1 | 0 | 0 |
| lamp really 4500 K, 3200 K, stated 5600 K | 156, 108 | 2.0 | 0 | 0 |
| elevation really 62°, 65°, stated 60° | 160, 142 | 2.6 | 0 | 0, 34 |
| azimuth really 5°, 10° off | 128, 113 | 2.7 | 0 | 50, 59 |
| NA really 0.15, 0.25, stated 0.05 | 155, 97 | 1.1 | 0 | 90, 91 |

- **The viewing setup matters most.** A 5° error in elevation or azimuth, or a
  much wider aperture than stated, moves dozens of tiles past 15 nm although the
  image is read correctly.
- **Noise** is the only tested image fault that pushes the reading itself past
  15 nm, from σ 0.03.
- **Indeterminate comparisons** grow with under- and over-exposure and with a
  warm lamp. Noise can also lift a marginal tile over the dark threshold, which
  is why σ 0.03 has more usable tiles than the baseline.
- At the baseline, 156 of 480 tile-views are usable: 23 of 87 gratings per
  azimuth on gf180mcuD, 21 of 51 on SG13G2 and SG13CMOS5L, and 13 of 51 on
  sky130A. The rest are predicted to send no light or a gamut primary, or are
  too dark at this exposure.

Gratings with no usable wavelength at either azimuth in the baseline:

| Swatch | Count | Tiles (pitch in µm, line angle) |
|---|---|---|
| gf180mcuD | 43 | Metal1 and Metal5: every pitch from 1.2 at 0° and 45°, 1.2 to 1.4 at 90° and 135°; Metal1 0.5 and 0.7 at 0° and 45°; all three mixed |
| SG13G2, SG13CMOS5L | 17 each | Metal1: 1.3 to 1.7 and 2.1 at 0° and 45°; 1.3 at 90° and 135°; all three mixed |
| sky130A | 27 | met2: 0.3, 0.4 and 1.2 to 1.4 at every angle; 0.5 and 0.7 at 0° and 45°; all three mixed |

**These results do not carry over to a physical camera as they stand.** The
image and the prediction share one model, so a 2 nm error says the reading code
works, not that silicon will match. The sweep assumes an ideal sRGB camera,
uniform collimated light, uniform tiles and no glare, scatter, dust, lens
distortion, chromatic aberration, compression or demosaicing. A real camera's
colour response differs from sRGB, by an amount this sweep does not estimate.
The passivation stack is still an assumption. The simulator saves tagged PNGs.
The scorer reports these as `simulated` even if the capture metadata says
`photograph`. Simulated files belong outside `measurements/`.

## Use

```sh
pip install -e '.[test]'
chip-art build art/owl/owl.yaml     # -> art/owl/build/
chip-art swatch -o art/swatch/build
chip-art swatch --process sg13g2    # the swatch for another process
chip-art corner-swatch -o art/corner_swatch/build
chip-art catalogue                  # every recipe the swatch measures
chip-art catalogue --process sky130A
chip-art score PHOTO REPORT --corners X,Y X,Y X,Y X,Y --capture capture.yaml  # "Scoring a photograph"
pytest -q
python3 scripts/check_committed_macros.py  # committed macros == what the specs make
```

A spec is a short YAML file: see the docstring of `compose.py` and
[`art/owl/owl.yaml`](art/owl/owl.yaml). To put a macro on a die, add its
GDS, LEF, Verilog and Liberty as a LibreLane macro, as the wafer.space
template does for its logo. By default the GDS marks the metal-fill exclusion with
PMNDMY (152/5) on gf180mcuD, NoMetFiller (160/0) on IHP and the fill-block
purpose (98) on li1 and every metal on sky130A.

A spec can select per-metal markers declared by its process. For example,
`nofill: [Metal2.nofill, Metal3.nofill]` replaces the SG13CMOS5L default
with two keep-outs over the same region. An unavailable marker is a build
error naming the layer.

A spec may `forbid` layers: metals of its process, or `fill_exclusion` for
the fill-exclusion marker. A forbidden metal gets no shapes and no LEF
obstruction, and an ink that needs one fails, naming it. Forbidding
`fill_exclusion` leaves the marker out of the GDS, so nothing keeps the
die's dummy fill off the macro. A spec that forbids fill exclusion and also
selects `nofill` markers is an error.

A spec may also `cover`: covering metal the previews assume over the whole
artwork, layer to pattern, such as power straps. It changes no macro file;
each view gets a second preview, `*.covered.png`, a prediction like the
first. Every preview the build writes is a prediction, and its JSON entry
says so.

### Processes

The generator keeps no process fact in its code. A process is a YAML
description of what it needs to know: the database unit and grid, the edge
angles a polygon may have, the slotting and wide-metal rules, the boundary
and fill-exclusion layers, and the planarised surface below the assumed
passivation. It also gives each metal's rules, height, material and short
display name for the calibration key, and `wide_rule`, how the deck finds the
metal that needs the wide spacing.
The [shipped descriptions](src/gf180_chip_art/processes) are `gf180mcuD`
(the default), `sg13g2`, `sg13cmos5l` and `sky130A`. Required geometry and
stack keys are validated on load. A metal's `material` (and the `substrate`)
is one of `Al`, `Cu` or `Si`; the copper constants are Johnson and Christy's
(cited in [`materials.py`](src/gf180_chip_art/materials.py)).

A rule a process does not have is written `none`, never a number chosen not to
bind: `min_area`, `max_unslotted_um`, `wide_um` and a layer's `wide_space` and
`wide_rule`. The keys stay required (a missing or empty value fails the load),
no other key accepts `none`, `wide_space` and `wide_rule` are `none` together,
and a layer with a wide rule needs a `wide_um`; a `wide_um` that no layer uses
is allowed. Without a wide rule, slots and the gutter between differently
patterned pixels are `min_space` wide.

A process may give one film above the nitride, such as a polyimide, as
`top_film: {thickness_nm: ..., index: ...}` (a real index of at least 1). It
changes the bright-field predictions; the oblique model ignores flat films.
The build report records it as `top_film_assumed`, which the scorer reads back.

A process can also supply `passivation_nm`,
the oxide and nitride thicknesses used when an artwork omits `passivation`.
For gf180mcuD the model assumes 500 and 600 nm. Both IHP descriptions use
1500 and 400 nm from the PDK cross sections. `sky130A` uses 600 nm of oxide
and no nitride: its cross section deposits one 600 nm passivation film
without naming its material, and the model takes it as oxide and leaves the
polyimide above it out. All of them assume bulk Al, Si, SiO₂ and Si₃N₄
optical constants. The previews predict appearance.

The [metal steps](art/metal_steps) place one bar on each routing metal.

```sh
chip-art build art/metal_steps/sg13g2.yaml
chip-art build art/metal_steps/sg13cmos5l.yaml
chip-art build art/metal_steps/sky130A.yaml
```

Every command takes `--process NAME_OR_FILE`, and an artwork spec may name
its own with `process:`. The swatch takes its cell name, pixel and tile from
that process (`sg13g2_swatch`, ...; `--tile-um` and `--pixel-um` override the
sizes). An exact shipped name selects the package
description. Relative paths in a spec start in the spec's directory, and
relative paths passed to `--process` start in the current directory. Use
`./NAME` to select a local file that shares a shipped name. The build JSON records the
process for verification. CI runs each committed layout through its own
pinned PDK. [Layout verification](layout/README.md) describes how to
reproduce the runs.

## Built agent-native

Every specification, decision record, testbench, and line of documentation in
this repo is produced by AI agents working from a ratified spec and an
append-only evidence trail — not human-authored work that agents merely
assisted with. Verification is the product: every claim traces to a recorded
result. Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction gets
filed as a public issue against the tool itself, so the fix benefits everyone
using gf180mcu, not just this repo.

## Target specification

These seven rows apply to gf180mcuD. IHP process qualification is recorded
in [DR-0002](spec/decision-records/DR-0002-ihp-processes.md), forbidden
layers, the Tiny Tapeout owl and covering metal in the preview in
[DR-0003](spec/decision-records/DR-0003-forbidden-layers.md), and the
sky130A process in
[DR-0004](spec/decision-records/DR-0004-sky130-process.md).
[DR-0005](spec/decision-records/DR-0005-owl-nofill.md) amends the Tiny
Tapeout owl's fill keep-out.

| Parameter | Target | Stretch |
|---|---|---|
| PDK DRC, every committed macro (KLayout runset, variant D) | 0 artwork violations after the nine whole-die control adjustments, with no unexpected control findings | |
| Legaliser removals, committed artwork and randomized mixtures | 0 polygons | |
| Rebuild reproducibility (GDS, LEF, .v, .lib) | byte-identical | |
| Layers used | Metal1–Metal5 drawn, 0/0 boundary, 152/5 PMNDMY; no vias, no nets | front-end layers with full DRC coverage |
| Owl macro area | 140 × 140 µm (corner) | 200 and 300 µm (core) |
| Distinct colours under one oblique view, measured on silicon | — | ≥ 6 |
| Predicted vs measured hue, swatch gratings | — | within 15 nm dominant wavelength |

This table is a summary. [`spec/target-spec.md`](spec/target-spec.md) carries
the same rows with a test condition and an evidence source for each, and
[`spec/decision-records/DR-0001-target-spec.md`](spec/decision-records/DR-0001-target-spec.md)
records the decisions behind them. `tests/test_target_spec.py` fails if the
two tables diverge. The specification and [all five decision records](spec/README.md)
carry `Status: RATIFIED`, effective on merge of the PR for issue #99.
The two silicon stretches still await measurements.

Ratification of a spec row or bound requires an EE review and a market
review. A process record alone requires EE review. An unclear case needs
both. Reviewers must be distinct from each other and from the PR and
design authors. They follow centrally pinned instructions and record their
reviews against the final head. A push restarts the reviews. Once every
review that applies approves that head, the PR can merge without operator
sign-off. The operator can veto for 24 hours after the merge.

## Repo layout

```
src/gf180_chip_art/  the generator: process descriptions, patterns, legaliser, optics, builder, CLI
art/                 artwork specs and committed macros (art/owl, art/wafer_space, art/wafer_space_v2 and art/deepai are marks: see each NOTICE)
scripts/             PDK DRC runner, area measurement and offline record check used by CI; the 1D RCWA solver and grating benchmark
tools/               (pointer only: the generator is in src/)
tests/               legality stress tests, optics, PDK fact checks, spec table guard, the Tiny Tapeout allowlist record
layout/              PDK DRC ledger and measured area record
optics/              the grating RCWA benchmark results (optics/grating_rcwa.json)
spec/                target specification and five decision records
WORK_LOG.md          merged PRs and closed issues, maintained by the Guide role
WORK_PLAN.md         backlog snapshot from label state, maintained by the Guide role
```

## License

Apache License 2.0 — see [LICENSE](LICENSE) — except `art/owl/`, a Two AM
Logic mark under its own [NOTICE](art/owl/NOTICE); `art/wafer_space/` and
`art/wafer_space_v2/`, derived from the wafer.space template's Apache-2.0
logo image, whose mark belongs to wafer.space
([NOTICE](art/wafer_space/NOTICE), [NOTICE](art/wafer_space_v2/NOTICE)); and
`art/deepai/`, a DeepAI, Inc. mark under its own
[NOTICE](art/deepai/NOTICE).
