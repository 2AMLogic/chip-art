"""The committed DRC coverage record, offline: it covers every committed macro
at the CI pins, and the parser finds the gaps it exists to state. CI job
``pdk-drc`` derives the record again from the deck runs."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RECORD = json.loads((ROOT / "spec" / "drc-coverage.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def coverage():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import drc_coverage
    finally:
        sys.path.pop(0)
    return drc_coverage


def test_record_covers_every_macro_at_the_ci_pins(coverage):
    assert set(RECORD) == set(coverage.RUNSETS)
    macros = sorted(ROOT.glob("art/*/build/*.gds"))
    for name, row in RECORD.items():
        runset = coverage.RUNSETS[name]
        mine = [gds for gds in macros if coverage.runset_for(gds) == runset]
        assert row["macros"] == [gds.stem for gds in mine]
        expected = {**coverage.ci_pins(ROOT, runset), **runset.deck_fields()}
        assert {key: row[key] for key in expected} == expected
        layers = set().union(*map(coverage.stream_layers, mine))
        assert row["layers_in_stream"] == [f"{n}/{d}" for n, d in sorted(layers)]
        assert {path.as_posix() for path in (runset.deck, *runset.extra_decks)} <= set(row["deck_sha256"])


def test_every_drawn_metal_has_rules(coverage):
    for name, row in RECORD.items():
        metals = {"{}/{}".format(*layer.gds) for layer in coverage.RUNSETS[name].geometry.layers.values()}
        assert metals <= set(row["layers_in_stream"])
        assert not metals & set(row["layers_in_stream_without_rules"])


def test_missing_rules(coverage):
    text = """m1.width(0.2).output('M1.a', 'width')
      m.space(0.2).output("M#{i}.b", "space")
      m.space(0.2).output(
        "M#{i}.z", "never run")
      seal.output('Seal.l', 'off')"""
    assert coverage.missing_rules(text, {"M1.a", "M2.b", "M3.b"}) == ["M#{i}.z", "Seal.l"]


def test_used_layers(coverage, tmp_path):
    deck = tmp_path / "deck.drc"
    deck.write_text("""m1 = get_polygons(8, 0)
m1_count = m1.count
logger.info("m1 has #{m1_count} polygons")
# nofill.output('not', 'a use')
nofill = get_polygons(160, 0)
nofill_count = nofill.count
logger.info("nofill has #{nofill_count} polygons")
extract.call(:top, 81, 0)
m2_wildcard = "69/20"
m2 = polygons(m2_wildcard)
m1.width(1).output('M1.a', 'width')
top.width(1).output('MT.1', 'width')
""")
    assert coverage.used_layers(coverage.code(deck)) == {(8, 0), (81, 0), (69, 20)}
