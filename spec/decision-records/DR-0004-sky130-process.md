# DR-0004: Qualifying artwork on SkyWater sky130A

Status: RATIFIED

Date: 2026-12-28. Proposed in #70, step 5 of the plan in #67. It follows
[DR-0002](DR-0002-ihp-processes.md) for the first process outside IHP and
changes no row or bound of [DR-0001](DR-0001-target-spec.md).

## Context

sky130 needs what SG13G2 and SG13CMOS5L got in #68: a description read from
the PDK, a pinned DRC deck with an explicit set of whole-die rules, and
evidence for the exact macro a die integrates. Three things differ from the
IHP records and are decided here: where the pinned files come from, which of
the two KLayout decks in the PDK is the one to run, and what keeps the flow's
fill out of a macro when the process has no single marker for it.

## Decision

**D1. The generator may ship floating-metal artwork for sky130A.** The block
is what it is on the other processes: metal only, no vias, no nets, no
front-end layers.

**D2. The pins are the KLayout and magic files one open_pdks revision
installs.** open_pdks `f6eeac7d` builds sky130A from its own magic technology
files and from two repositories whose commits its reference file
`sky130/sky130.json` names: `fossi-foundation/mpw_precheck` for the DRC deck
and `fossi-foundation/sky130_klayout_pdk` for the 2.5D view and the cross
section. The CI workflow pins all three commits
(`SKY130_OPDKS_COMMIT`, `SKY130_PRECHECK_COMMIT`, `SKY130_KLAYOUT_COMMIT`),
checks them out without their test data, and
`tests/test_sky130_pdk_facts.py` fails if the deck's and the view's commits
are not the ones the pinned open_pdks references. The DRC ledger binds to the
deck's commit. A Ciel build of that open_pdks revision installs the same
deck, 2.5D view and cross section byte for byte, and the magic technology
file after its preprocessor substitutions.

**D3. The deck is `sky130A_mr.drc`, run whole.** It is the magic-rules deck
the MPW precheck applies and open_pdks installs as sky130A's own; the older
`sky130A.lydrc` beside it fixes its front-end group off. Its rule groups are
switches, and the runset passes and records every one: `feol`, `beol` and
`offgrid` on; `floating_met` off, the deck's default, because artwork metal is
floating by design and that switch would flag every shape of it; `seal` and
`sram_exclude` off. `seal` has to be passed: the other five default to off, but
the deck runs its seal-ring rules when `seal` is omitted. The ledger row
carries the switches, and a live run with other ones does not match it.
Under the [sky130A manual scope](../target-spec.md#sky130a-manual-scope),
this leaves Periphery rule `x.22` unresolved. An integrator needs to
establish that the intended run accepts these floating shapes.

**D4. No whole-die rule is eligible.** The deck has no density or coverage
rule. It leaves the only layers on the empty control, the boundary (235/4) and
the fill blocks (67/98 to 72/98), unchecked. So nothing fires on the control
and no artwork finding is excused. The runset's `die_rules` is empty:
the control must be clean and every finding on the artwork counts.

**D5. The fill exclusion is a list of layers.** sky130 has no single marker:
magic's fill generator keeps fill away per layer, and reads the fill-block
purpose back from GDS as the obstruction types of its fill styles. The
description names the alternate purpose on the regular layer numbers
(`ALTLIBLOCK` 67/98, `ALTMET1BLOCK` to `ALTMET5BLOCK` 68/98 to 72/98), which
the pinned technology file reads into the same types as the older
`FILLOBS*` numbering. `Process.fill_exclusion` therefore holds one or more
`[layer, datatype]` pairs. A sky130A macro writes all six by default.
The gf180mcuD and IHP descriptions each default to one marker. The
SG13CMOS5L owl selects its own pair of markers under
[DR-0005](DR-0005-owl-nofill.md).

## Process data and optical predictions

The [CI workflow](../../.github/workflows/ci.yml) pins the three commits and
KLayout. Every geometry value is read from the deck `sky130A_mr.drc` for the
aluminium back-end flow it fixes, and re-read by the test:

| Value | met1 | met2 | met3 | met4 | met5 | Source |
|---|---|---|---|---|---|---|
| Drawing layer | 68/20 | 69/20 | 70/20 | 71/20 | 72/20 | deck wildcards, d25 view |
| Minimum width (µm) | 0.14 | 0.14 | 0.30 | 0.30 | 1.60 | `mN.1` |
| Minimum space (µm) | 0.14 | 0.14 | 0.30 | 0.30 | 1.60 | `mN.2` |
| Space around metal wider than 3 µm (µm) | 0.28 | 0.28 | 0.40 | 0.40 | — | `m1.3ab`, `m2.3ab`, `m3.3cd`, `m4.5ab` |
| Minimum area (µm²) | 0.083 | 0.0676 | 0.24 | 0.24 | 4.0 | `m1.6`, `m2.6`, `m3.6`, `m4.4a`, `m5.4` |

"Wide" means wider than 3 µm: the deck erodes each metal by 1.5 µm on every
side and asks for the wider space around whatever is left. A 3.000 µm square
erodes to nothing and is not wide. A 3.005 µm square, one grid step larger, is.
met5 has no such rule, so its wide space is its space. The database unit is
0.001 µm (the KLayout technology) and the grid 0.005 µm (the deck's
`mN_OFFGRID` rules). The Al flow has no unslotted-width rule; the description's
limit is set at 1 mm, beyond any macro, and the test fails if a slotting rule
leaves the Cu-flow blocks.

The generator enforces the four edge directions, 0, 45, 90 and 135 degrees,
consistent with Periphery rule `x.3a`. The deck's `mN_angle` rules are described as
"non 45 degree angle", but they flag only outside corners sharper than 45°. A
square turned by 36.87° has no edge in the four directions and passes the whole
deck. A clean report therefore says nothing about edge directions. The
generator checks every edge itself (`violations()` in
`src/gf180_chip_art/legalize.py`) and flags that square on all five metals.

The outline is `prBoundary.boundary` (235/4). The fill exclusion is D5's
six fill-block layers.

Heights come from the PDK's cross section `sky130.xs`, the only file that
states the inter-level dielectrics and their planarisation: met1 and met2 are
0.36 µm thick, met3 and met4 0.845 µm and met5 1.26 µm, with top surfaces at
1.730, 2.360, 3.625, 4.860 and 6.625 µm. The last dielectric is planarised to
the bottom of met5, 5.365 µm, which is the modelled field surface. The
previews assume bulk Al reflectors for met1 to met5, a Si substrate and SiO₂
dielectric with the model's textbook optical constants; the PDK names the
layers but not their composition. The cross section deposits one 600 nm
passivation film (`passv_thickness`) without naming its material: the model
takes it as oxide with no nitride, and the 6.1 µm polyimide above it
(`pi_thickness`) is not modelled. Colours remain predictions pending
photographs on silicon.

## Acceptance evidence

CI runs the whole deck, with D3's switches, on the artwork and on a cell
containing just its outline and fill blocks. The control must fire nothing
and every artwork finding counts. CI repeats the
[pinned sky130 fact checks](../../tests/test_sky130_pdk_facts.py) and compares
live counts with the [ledger](../../layout/pdk-drc.jsonl), bound to the GDS
hash, deck path, switches, deck commit and KLayout version. The
[coverage record](../drc-coverage.json) gives the deck's hash, the manual
sections it covers, the rules these switches leave out and the layers it
has no rule for. The [metal-step macro](../../art/metal_steps)
`sky130A_steps` places one isolated
bar on every metal, rebuilds byte-for-byte and requires zero legaliser
removals on every drawn layer. This process record requires EE review.

## Where it lives

- `src/gf180_chip_art/processes/sky130A.yaml` is the description.
- `scripts/pdk_drc.py` holds the runset (`SKY130`): the deck path under
  `SKY130_PDK_ROOT`, the empty `die_rules` and the recorded switches;
  `Runset.switches` and `Runset.commit_env` are new.
- `scripts/check_drc_records.py` compares a record's `switches` with the live
  run.
- `tests/test_sky130_pdk_facts.py` re-reads every value from the pinned
  checkouts and runs the deck on the turned square and on sharp corners;
  `tests/test_pdk_drc.py` covers the runset's switches, the
  control and the commit the ledger binds to.
- `art/metal_steps/sky130A.yaml` builds `sky130A_steps`.

## Consequences

- `Process.fill_exclusion` is a tuple of pairs in every description. The
  area record names the sky130 keep-out `fill_block` and lists its layers.
- The legaliser's wide-metal test follows the deck's derivation, as the
  description's `wide_rule` says: the edges of the part of a polygon that
  survives a 1.5 µm erosion on every side need the wide space, so a solid
  with a thin protrusion or a notch is held to it beside its core, as
  `m1.3ab` and its sisters hold it; met5 has no wide metal to find, and the
  floor of its own spacing decides. #79 replaced the earlier whole-polygon
  test, which let such a solid keep a near neighbour the deck flags.
  `tests/test_wide_spacing.py` compares the check with the pinned deck on a
  plain, an armed and a notched block. The full deck remains the acceptance
  test.
- A build that forbids `fill_exclusion` on sky130 leaves all six blocks out.
