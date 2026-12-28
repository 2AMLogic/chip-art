# Grating RCWA benchmark

[`grating_rcwa.json`](grating_rcwa.json) is the record of
[`scripts/rcwa_benchmark.py`](../scripts/rcwa_benchmark.py): the preview's
thin-grating efficiency for the owl's cyan, orange and eyes strokes, side by
side with rigorous coupled-wave analysis (RCWA), on gf180mcuD and IHP
SG13CMOS5L. It is a prediction and a model check; nothing in it is a
measurement. The README summarises it in
[Grating brightness against a rigorous solver](../README.md#grating-brightness-against-a-rigorous-solver).

The solver is [`scripts/rcwa1d.py`](../scripts/rcwa1d.py), cross-checked
against the open-source solver [grcwa](https://github.com/weiliangjinca/grcwa)
0.1.3 (GPL-3.0; a research dependency, installed from its git commit and
imported by nothing else in this repository). The script's docstring carries
the conventions: geometry, optical constants, absorption sign, the order and
camera geometry, how the simple model's efficiency is read, and the common
brightness metric.

Regenerate (from the repository root, with the package installed; about four
minutes single-threaded):

```sh
OPENBLAS_NUM_THREADS=1 python scripts/rcwa_benchmark.py --out optics/grating_rcwa.json
```

The script exits non-zero if the uniform-metal control against
`optics.reflectance()`, the lossless energy check or the final convergence
refinement misses its tolerance; the tolerances are in the file.
`tests/test_rcwa_benchmark.py` checks the committed record's coverage,
tolerances and rankings, and the README table against the record, without the
solver installed.
