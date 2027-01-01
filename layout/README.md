# Layout verification

[`pdk-drc.jsonl`](pdk-drc.jsonl) is the append-only DRC record for the GDS
files in `art/*/build/`. Each line identifies the macro by repository-relative
path, SHA-256 and top cell. It records the process's deck suite, variant,
installed PDK commit, KLayout executable version, raw per-rule counts for
the artwork and empty control, and the verdict. Each process's documented
whole-die rules appear in both sets of counts, including explicit zeros.

On 2026-12-07, `klt drc --deck gf180mcu` (curated) was verified clean on
`art/owl` and `art/swatch` at klayout-tools commit `7ccd8687` with klayout
0.30.14; it is a local check only, and the PDK's own runset runs in CI through
[`scripts/pdk_drc.py`](../scripts/pdk_drc.py), not through klt.

From the repository root, verify the current GDS files against the toolchain
pins in [the CI workflow](../.github/workflows/ci.yml). With the project
installed, this check runs offline.

```sh
python3 scripts/check_drc_records.py
```

The `pdk-drc` CI job runs the deck on every macro with `--summary` pointed at
a scratch file, then compares what it wrote with the committed records:

```sh
python3 scripts/check_drc_records.py --live live-drc.jsonl
```

Each live row must repeat the last committed record with the same path, GDS
hash and pins, field for field: top cell, deck, extra decks, variant,
switches, both sets of counts, the totals derived from them and the verdict.
A differing field, or a live row with no committed record, fails naming the
GDS and the field. The comparison only reads `pdk-drc.jsonl`; the job never
appends to it.

To record a run, install the project dependencies and the workflow's KLayout
executable. Enable the pinned PDK with Ciel, then run the deck
on the changed macro.

```sh
export PDK_ROOT="$HOME/pdk"
PDK_COMMIT=$(python3 -c 'import yaml; print(yaml.safe_load(open(".github/workflows/ci.yml"))["env"]["PDK_COMMIT"])')
ciel enable "$PDK_COMMIT" --pdk-root "$PDK_ROOT" --pdk gf180mcuD
python3 scripts/pdk_drc.py art/owl/build/gf180_chip_art__owl_140.gds --summary layout/pdk-drc.jsonl
python3 scripts/check_drc_records.py
```

For IHP, point `IHP_PDK_ROOT` to an IHP-Open-PDK Git checkout at the
workflow's `IHP_PDK_COMMIT`. The build report selects `sg13g2` or
`sg13cmos5l`. Reports predating the process field use gf180mcuD. Use
`--process` when checking a standalone IHP GDS.

```sh
python3 scripts/pdk_drc.py art/metal_steps/build/sg13g2_steps.gds --summary layout/pdk-drc.jsonl
python3 scripts/pdk_drc.py art/metal_steps/build/sg13cmos5l_steps.gds --summary layout/pdk-drc.jsonl
```

Each IHP run executes the main, antenna, density and maximal decks from that
process, with density boundary sanity checks enabled. The main report and the
three additional `.lyrdb` files sit beside the GDS. [DR-0002](../spec/decision-records/DR-0002-ihp-processes.md)
lists the eligible global density rules for each empty control.

For sky130A, set `SKY130_PDK_ROOT` to a directory holding three Git checkouts
at the workflow's pins: `mpw_precheck` (`SKY130_PRECHECK_COMMIT`, the deck),
`sky130_klayout_pdk` (`SKY130_KLAYOUT_COMMIT`) and `open_pdks`
(`SKY130_OPDKS_COMMIT`). The run executes the deck
`mpw_precheck/checks/tech-files/sky130A_mr.drc`, the magic-rules deck
open_pdks installs as sky130A's own, with its front-end, back-end and
off-grid groups on and `floating_met`, `seal` and `sram_exclude` off. The
deck has no whole-die rule: the control must fire nothing and every finding
on the artwork counts. The record's `switches` say what ran, and a live row
must repeat them. [DR-0004](../spec/decision-records/DR-0004-sky130-process.md)
has the reasoning and the pins.

```sh
python3 scripts/pdk_drc.py art/metal_steps/build/sky130A_steps.gds --summary layout/pdk-drc.jsonl
```

`art/owl/build/sg13cmos5l_owl.gds` is an IHP macro built for Tiny Tapeout's
layer allowlist.
Its control carries the PR boundary and both selected markers, Metal2.nofill
(10/23) and Metal3.nofill (30/23). Each marker covers the 140 × 140 µm
boundary. The area record counts their union once under `fill_block`.
[DR-0003](../spec/decision-records/DR-0003-forbidden-layers.md) and
[DR-0005](../spec/decision-records/DR-0005-owl-nofill.md).

After a toolchain change, recheck every GDS that uses it. Commit the
appended lines so earlier runs remain readable. The checker uses the last
entry matching each path, hash and pair of CI pins. A failed run for those
inputs supersedes an earlier pass. The runner also writes the artwork's raw
`.drc.lyrdb` beside its GDS.

## Measured area

[`area.json`](area.json) is the post-layout area of every macro in
`art/*/build/*.gds`, read from each GDS with the `klayout` Python package by
[`scripts/measure_area.py`](../scripts/measure_area.py). For each macro it
gives the bounding box, PR boundary and metal-fill exclusion. On gf180mcuD
the two layers are 0/0 and 152/5 (PMNDMY). IHP defaults to 189/0 and 160/0
(NoMetFiller). On sky130A they are 235/4 and the fill-block purpose (98) on
li1 and every metal, recorded as `fill_block` with its layers and the union
of their areas. Areas are recorded as
integer database units with exact `µm²` and `mm²`. The README's
`Area (measured, post-layout)` line is the record's `readme_line`: the
smallest and largest PR-boundary area over the macros. PMNDMY is a keep-out
area, never a smaller footprint: on a staircase macro it is part of the
boundary.

A macro enters the record only when the last record for its path in
`pdk-drc.jsonl` is clean, carries the GDS's SHA-256 and matches the PDK
commit and KLayout version pinned in the CI workflow. After changing a
macro or either pin, append fresh DRC evidence before measuring. Any macro
without an eligible record fails the run, naming it, and nothing is
written. With the project dependencies installed, from the repository root:

```sh
python3 scripts/measure_area.py
```

Commit the record with the GDS files it measures. `pytest -q` measures the
committed macros again and fails if the record, the GDS files, the DRC
ledger and the README's line disagree.
