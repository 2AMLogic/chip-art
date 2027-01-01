"""The committed DRC coverage record, offline: it covers every committed macro
at the CI pins, and the parser finds the gaps it exists to state. CI job
``pdk-drc`` derives the record again from the deck runs."""

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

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
        mine = {gds.relative_to(ROOT).as_posix(): gds for gds in macros if coverage.runset_for(gds) == runset}
        assert list(row["macros"]) == list(mine)
        expected = {**coverage.ci_pins(ROOT, runset), **runset.deck_fields()}
        assert {key: row[key] for key in expected} == expected
        assert {path.as_posix() for path in (runset.deck, *runset.extra_decks)} <= set(row["deck_sha256"])
        assert set(row["rules"]) == {path.name for path in (runset.deck, *runset.extra_decks)}
        for path, entry in row["macros"].items():
            assert entry["sha256"] == hashlib.sha256(mine[path].read_bytes()).hexdigest()
            assert (entry["verdict"], entry["artwork_violations"]) == ("clean", 0)
            assert entry["layers"] == coverage.layer_names(coverage.stream_layers(mine[path]))
            for deck, common in row["rules"].items():
                listed = {*common, *entry["reports"][deck]["not_in_every_report"]}
                assert entry["reports"][deck] == coverage.report_entry(listed, common)


def test_record_is_written_as_the_script_writes_it(coverage):
    text = (ROOT / "spec" / "drc-coverage.json").read_text(encoding="utf-8")
    assert coverage.render(RECORD) == text


def test_every_deck_has_a_reviewed_manual_scope(coverage):
    scopes = yaml.safe_load((ROOT / coverage.SCOPE).read_text(encoding="utf-8"))
    spec = (ROOT / "spec/target-spec.md").read_text(encoding="utf-8")
    assert scopes.keys() == RECORD.keys()
    for name, row in RECORD.items():
        scope = row["deck_scope"]
        assert scope == scopes[name]
        assert scope["manual"] in spec
        coverage.check_scope(name, scope, row)


def test_check_rejects_a_record_without_the_manual_comparison(coverage, tmp_path, monkeypatch, capsys):
    # Replay all the otherwise matching observations without an installed PDK.
    observations = {name: {k: v for k, v in row.items() if k != "deck_scope"} for name, row in RECORD.items()}
    for runset in coverage.RUNSETS.values():
        monkeypatch.setenv(runset.pdk_env + "_ROOT", str(tmp_path))
    monkeypatch.setattr(coverage, "coverage", lambda runset, *_: observations[runset.name])
    monkeypatch.setattr(sys, "argv", ["drc_coverage.py", "--check"])
    assert coverage.main() == 0
    record = tmp_path / "drc-coverage.json"
    record.write_text(json.dumps({**RECORD, "sky130A": observations["sky130A"]}), encoding="utf-8")
    monkeypatch.setattr(coverage, "RECORD", record)
    assert coverage.main() == 1
    assert "sky130A: deck_scope: committed None" in capsys.readouterr().err


def test_scope_expires_when_a_rule_file_or_argument_changes_even_with_identical_reports(coverage):
    row = RECORD["gf180mcuD"]
    files = dict(row["deck_sha256"])
    slots = next(path for path in files if path.endswith("/mslot.rb"))
    files[slots] = "0" * 64
    for change in ({"deck_sha256": files}, {"deck_arguments": ["variant=A"]}, {"pdk_commit": "0" * 40}):
        with pytest.raises(ValueError, match="review the scope"):
            coverage.check_scope("gf180mcuD", row["deck_scope"], {**row, **change})


def test_missing_or_unpinned_disclosure_is_refused(coverage):
    row = RECORD["sg13g2"]
    scope = row["deck_scope"]
    sections = dict(scope["sections"])
    del sections["antenna.drc"]
    for key, value in (("sections", sections), ("exclusions", {}),
                       ("manual", scope["manual"].replace(row["pdk_commit"], "main"))):
        with pytest.raises(ValueError, match="sg13g2"):
            coverage.check_scope("sg13g2", {**scope, key: value}, row)


def test_section_examples_must_come_from_the_named_deck(coverage):
    row = RECORD["sg13cmos5l"]
    scope = row["deck_scope"]
    assert "M2.d" in row["rules"]["sg13cmos5l_maximal.drc"]
    sections = {**scope["sections"], "density.drc": {"5.15 metal area": ["M2.d"]}}
    with pytest.raises(ValueError, match=r"density.drc: 5.15 metal area"):
        coverage.check_scope("sg13cmos5l", {**scope, "sections": sections}, row)


def test_gf180_slot_stagger_and_dummy_fill_are_disclosed_outside_the_deck():
    row = RECORD["gf180mcuD"]
    gaps = " ".join(row["deck_scope"]["exclusions"].values())
    for rule in ("MSLOT.6", "DM.2a", "DM.9", "DM.10"):
        assert rule in gaps
    # A slotted macro needs a fresh assessment of MSLOT.6 even if DRC passes.
    for path in row["macros"]:
        report = json.loads((ROOT / path).with_suffix(".json").read_text(encoding="utf-8"))
        assert all(layer["slot_cuts"] == 0 for layer in report["layers"]), path


def test_every_drawn_metal_has_rules(coverage):
    """By name, for each metal: width and space at least, whatever the others list."""
    names = {"gf180mcuD": lambda m: ["MT.1", "MT.2a"] if m == "Metal5" else [f"M{m[-1]}.1", f"M{m[-1]}.2a"],
             "sky130A": lambda m: [f"m{m[-1]}.1", f"m{m[-1]}.2"]}
    for name, row in RECORD.items():
        layers = coverage.RUNSETS[name].geometry.layers
        listed = set().union(*row["rules"].values())
        for metal in layers:
            ihp = metal.replace("TopMetal", "TM").replace("Metal", "M")
            assert set(names.get(name, lambda _: [f"{ihp}.a", f"{ihp}.b"])(metal)) <= listed
        metals = {"{}/{}".format(*layer.gds) for layer in layers.values()}
        assert metals <= set().union(*(entry["layers"] for entry in row["macros"].values()))
        for entry in row["macros"].values():
            assert not metals & {*entry["layers_without_rules"], *entry["layers_only_enumerated"]}


def test_every_density_rule_the_control_may_explain_is_listed_only_on_a_finding(coverage):
    """DCF.1a is a spacing check, which its deck always lists."""
    for name, row in RECORD.items():
        forms = [coverage.form(rule) for rule in row["rules_only_on_a_finding"]]
        always = {r for r in coverage.RUNSETS[name].die_rules if not any(form.fullmatch(r) for form in forms)}
        assert always == ({"DCF.1a"} if name == "gf180mcuD" else set())


DENSITY_DECK = """
if m1_ratio > m1_k_val
  output_global_density_violation(report_channel,
                                  logger,
                                  'M1.k',
                                  "M1.k: Max. density", chip_bbox)
end
ratios.each do |ratio|
  if ratio < mn_j_val
    output_global_density_violation(report_channel,
                                    logger,
                                    "M#{met_no}.j",
                                    "M#{met_no}.j: Min. density", chip_bbox)
  end
end
output_local_density_violations(report_channel, logger, 'AFil.g2', "window", windows)
if metal3_ratio * 100 < 30
  extent.output('M3.4',
                'M3.4 : coverage')
end
extent.output('DBU', 'unit') if dbu != 0.001
if edgeseal_count > 1
  edgeseal.output('DEN.BND.2', 'several')
end
if ctx.metal_level_numerical >= 5
  if idx == 1
    m1.width(0.2).output('M1.a', 'width')
  end
  m2.space(0.2).output("M#{i}.b", "space")
end
unless PRECHECK_DRC
  slits.output("Slt.i_#{met}", "slit density")
end
"""


def test_finding_only_rules_are_told_from_switched_ones(coverage):
    found = {"M1.k", "M#{met_no}.j", "AFil.g2", "M3.4", "DBU", "DEN.BND.2"}
    assert coverage.finding_only(DENSITY_DECK) == found
    assert coverage.missing_rules(DENSITY_DECK, {"M1.a", "M2.b", "M2.j"}) == {*found, "Slt.i_#{met}"} - {"M#{met_no}.j"}


def test_a_rule_that_did_not_run_needs_a_reason(coverage):
    missing = {"Seal.l", "M1.k"}
    assert coverage.not_run("sg13g2", missing, {"M1.k"}) == {"runs only when a seal ring is drawn": ["Seal.l"]}
    with pytest.raises(ValueError, match=r"sg13g2: no report lists \['M1\.k'\]"):
        coverage.not_run("sg13g2", missing, set())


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
Marker = source.polygons("160/1")
Marker.ongrid(5.nm).output('OffGrid.Marker', 'grid')
Unused = source.polygons("160/2")
m1.width(1).output('M1.a', 'width')
top.width(1).output('MT.1', 'width')
""")
    assert coverage.used_layers(coverage.code(deck)) == {(8, 0), (81, 0), (69, 20), (160, 1)}


def test_a_layer_reached_by_name_lookup_is_enumerated(coverage):
    """The IHP seal-ring rule looks up every layer variable by name, so a layer
    nothing else uses still has a rule that can reach it."""
    layers = """metal1_drw = get_polygons(8, 0)
nometfiller_drw = get_polygons(160, 0)
metal1_drw.width(1).output('M1.a', 'width')
"""
    lookup = """layers = names.filter_map { |name| context.local_variable_get(name.to_sym) }
layers.each { |layer| layer.not(seal).output('Seal.l', 'outside') }
"""
    assert coverage.enumerated_layers(layers) == set()
    assert coverage.enumerated_layers(layers + lookup) == {(8, 0), (160, 0)}
    assert coverage.used_layers(layers + lookup) == {(8, 0)}


@pytest.fixture
def reports(coverage, tmp_path):
    """Write a report per macro listing the given rules, and read them back."""
    def write(process, *rules_per_macro, on_a_finding=frozenset()):
        runset = coverage.RUNSETS[process]
        macros = [tmp_path / f"{i}.gds" for i in range(len(rules_per_macro))]
        for gds, rules in zip(macros, rules_per_macro):
            listed = "".join(f"<category><name>{rule}</name></category>" for rule in rules)
            for _, report, _ in coverage.deck_runs(runset, tmp_path, gds.with_suffix(".drc.lyrdb")):
                report.write_text(f"<report-database><top-cell>{gds.stem}</top-cell><categories>{listed}</categories><items/></report-database>",
                                  encoding="utf-8")
        return coverage.rules_by_deck(runset, macros, tmp_path, on_a_finding)

    return write


def test_reports_of_a_deck_differ_only_in_finding_only_rules(coverage, reports):
    """A rule swapped for another in one macro's report keeps the count but fails."""
    same = reports("sky130A", ["m1.1", "m1.2"], ["m1.2", "m1.1"])["sky130A_mr.drc"]
    assert coverage.in_every_report(same) == ["m1.1", "m1.2"]
    with pytest.raises(ValueError, match=r"1\.drc\.lyrdb: \['m1\.2', 'other-rule'\]"):
        reports("sky130A", ["m1.1", "m1.2"], ["m1.1", "other-rule"])


def test_a_report_of_another_macro_is_refused(coverage, reports, tmp_path):
    """A report copied over another macro's lists the same rules, so only the
    cell it names gives it away."""
    reports("sky130A", ["m1.1"], ["m1.1"])
    macros = [tmp_path / "0.gds", tmp_path / "1.gds"]
    (tmp_path / "1.drc.lyrdb").write_bytes((tmp_path / "0.drc.lyrdb").read_bytes())
    with pytest.raises(ValueError, match=r"1\.drc\.lyrdb: for top cell 0, not 1"):
        coverage.rules_by_deck(coverage.RUNSETS["sky130A"], macros, tmp_path)


def test_a_layout_that_meets_a_density_limit_is_accepted(coverage, reports):
    """Meeting Metal2's minimum density takes M2.j out of the report, and
    passing the maximum puts M2.k in."""
    sets = ["M2.a", "M2.j"], ["M2.a"], ["M2.a", "M2.k"]
    with pytest.raises(ValueError, match=r"\['M2\.j'\]"):
        reports("sg13cmos5l", *sets)
    found = reports("sg13cmos5l", *sets, on_a_finding={"M#{met_no}.j", "M#{met_no}.k"})["density.drc"]
    common = coverage.in_every_report(found)
    assert common == ["M2.a"]
    entries = [coverage.report_entry(rules, common) for rules in found.values()]
    assert [entry["not_in_every_report"] for entry in entries] == [["M2.j"], [], ["M2.k"]]
    assert len({entry["sha256"] for entry in entries}) == 3


def test_losing_one_metals_rule_in_every_report_is_a_difference(coverage, reports):
    """Renaming M2.2a alike in every report keeps the count, the agreement
    between macros and a match for the source's M#{idx}.2a."""
    row = RECORD["gf180mcuD"]
    (deck, rules), = row["rules"].items()

    def check(rules):
        found = reports("gf180mcuD", *[rules] * len(row["macros"]))[deck]
        common = coverage.in_every_report(found)
        return coverage.differences(
            [row["rules"][deck], [entry["reports"][deck] for entry in row["macros"].values()]],
            [common, [coverage.report_entry(listed, common) for listed in found.values()]], "record")

    assert check(rules) == []
    swapped = [re.sub(r"^M2\.2a$", "M9.2a", rule) for rule in rules]
    assert len(swapped) == len(rules) and coverage.missing_rules("m.output(\"M#{idx}.2a\", '')", set(swapped)) == set()
    assert check(swapped)
    assert coverage.differences({"rules": rules}, {"rules": sorted(swapped)}, "gf180mcuD") == [
        "gf180mcuD: rules: only committed ['M2.2a'], only live ['M9.2a']"]
