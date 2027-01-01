# DR-0002 — Qualifying artwork on an additional process

Status: RATIFIED

## Decision

The generator may ship floating-metal artwork for SG13G2 and SG13CMOS5L.
Each process has its own description, DRC runset and evidence for the exact
macro a die can integrate. The seven rows of the
[target specification](../target-spec.md) apply to gf180mcuD.
The blocks on all three processes have no pins, nets, vias or front-end layers.

## Process data and optical predictions

The [CI workflow](../../.github/workflows/ci.yml) pins IHP-Open-PDK and
KLayout. Each IHP description uses its process's technology LEF for database
units, the KLayout layer map and rule tables for geometry, and the 2.5D view
for metal heights. SG13G2 has M1–M5 and TM1–TM2. SG13CMOS5L has M1–M4 and
TM1. Both use prBoundary (189/0) and NoMetFiller (160/0). The LEF obstructs
every routing metal over the fill exclusion. [DR-0003](DR-0003-forbidden-layers.md)
records the exception for the owl built for Tiny Tapeout's CMOS5L allowlist.
It obstructs Metal2 and Metal3 only. Its subsequent per-metal fill keep-outs
are recorded in [DR-0005](DR-0005-owl-nofill.md).

The generator uses conservative dimensions it can enforce for mixed
patterns. Ordinary metals use the width required for bends and the spacing
required for long, wide parallel runs. TM2 also uses its wide-line spacing.
The area floor for each thick top metal is its minimum-width square. The
full deck remains the acceptance test for the resulting polygons.

Both IHP previews assume bulk Al reflectors, Si substrate, SiO₂ dielectric
and Si₃N₄ nitride with the model's textbook optical constants. The nominal
oxide and nitride thicknesses are 1500 and 400 nm in both PDK cross sections
(`t_passi1`, `t_passi2`). The modeled field surface is at the last planarised
dielectric in each cross section, 11.23 µm on G2 and 7.40 µm on CMOS5L.
The model neglects metal caps and surface roughness. Artwork specs may
override the two film thicknesses. Colours remain predictions pending
photographs on silicon. [Pinned IHP PDK](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/e73adb4045731ddec21634146d536380057f6a26)

## Acceptance evidence

For each process, CI runs the main, antenna, density and maximal KLayout
decks on the artwork and on a cell containing just its original boundary
and fill exclusion. The density deck uses the PR boundary as the die area.
A bare macro therefore trips the following global minima, which the
integrating die must meet with its own layout and fill.

| Process | Global minimum-density rules eligible for comparison with the control |
|---|---|
| SG13CMOS5L | `AFil.g` (active), `GFil.g` (gate poly), `M1.j` through `M4.j` (ordinary metals), `TM1.c` (top metal) |
| SG13G2 | The same seven rules plus `M5.j` and `TM2.c` for its two additional metals |

For each listed rule the artwork may have at most the control's count.
Every finding on either layout for any other rule fails, including local
density, maximum density, forbidden layers and slit checks. CI repeats the
[pinned PDK fact checks](../../tests/test_ihp_pdk_facts.py) and compares
live counts with the [ledger](../../layout/pdk-drc.jsonl), bound to the GDS
hash, deck suite, PDK commit and KLayout version. The
[DRC coverage](../target-spec.md#drc-coverage) section gives the deck files'
hashes, the rules listed only on a finding, the rules that did not run and what
the decks check on the boundary and fill-exclusion layers. The two
[metal-step macros](../../art/metal_steps) exercise every routing metal,
rebuild byte-for-byte and require zero legaliser removals on every drawn
layer. This process record requires EE review.
