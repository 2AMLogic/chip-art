"""The PDK DRC runner, without the ``klayout`` CLI: the verdict is fed plain
counts, the report reader a tiny ``.lyrdb``, and the control cell is built
from a tiny GDS. ``PDK_ROOT`` is read only inside ``main()``, so no PDK is
needed either."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from klayout import db

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "pdk_drc.py"
DIE_RULES = {"DCF.1a", "DCF.1b", "M1.4", "M2.4", "M3.4", "M4.4", "M5.4", "MT.3", "PL.8"}
OTHER = "pr_bndry_ACUTE"
DESC = {rule: f"{rule} : whole-die rule" for rule in DIE_RULES}
DESC[OTHER] = "pr_bndry_ACUTE : PR boundary acute angle"


@pytest.fixture(scope="module")
def drc():
    spec = importlib.util.spec_from_file_location("pdk_drc", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def no_klayout_cli(monkeypatch):
    """Only a test's own stand-in may answer ``subprocess.run``."""
    def refuse(cmd, *args, **kwargs):
        raise AssertionError(f"the klayout CLI must not run in tests: {cmd}")

    monkeypatch.setattr(subprocess, "run", refuse)


def _lyrdb(path: Path, quote: str = "", items=("M1.4", "M1.2a", "M1.2a")) -> Path:
    """A report in the deck's own format: every category the deck defines,
    with its description, then one item per finding."""

    def category(name, description):
        return (f"  <category>\n   <name>{quote}{name}{quote}</name>\n"
                f"   <description>{description}</description>\n"
                "   <categories>\n   </categories>\n  </category>\n")

    def item(name):
        return (f"  <item>\n   <tags/>\n   <category>'{name}'</category>\n"
                "   <cell>art</cell>\n   <visited>false</visited>\n"
                "   <multiplicity>1</multiplicity>\n   <comment/>\n   <image/>\n"
                "   <values>\n    <value>polygon: (0,0;0,140;140,140;140,0)</value>\n"
                "   </values>\n  </item>\n")

    text = ('<?xml version="1.0" encoding="utf-8"?>\n<report-database>\n <categories>\n'
            + category("M1.4", "M1.4 : Metal1 coverage over the entire die\n   shall be &gt;30%")
            + category("M1.2a", "M1.2a : min. metal1 spacing : 0.23µm")
            + category("MT.3", "MT.3 : MetalTop coverage over the entire die shall be &gt;30%")
            + category("CO.9", "")
            + " </categories>\n <items>\n" + "".join(item(name) for name in items)
            + " </items>\n</report-database>\n")
    path.write_text(text, encoding="utf-8")
    return path


def _artwork(path: Path, boundary=((0, 0), (152, 5)), dbu=0.001) -> Path:
    """A tiny macro at the given database unit: each boundary layer on the top
    cell and in a child, metal on both."""
    ly = db.Layout()
    ly.dbu = dbu
    top = ly.create_cell("art")
    child = ly.create_cell("child")
    for layer in boundary:
        top.shapes(ly.layer(*layer)).insert(db.Box(0, 0, 140000, 10000))
        child.shapes(ly.layer(*layer)).insert(db.Box(50000, 50000, 60000, 60000))
    top.shapes(ly.layer(34, 0)).insert(db.Box(10000, 10000, 20000, 20000))
    child.shapes(ly.layer(34, 0)).insert(db.Box(0, 0, 500, 500))
    top.shapes(ly.layer(129, 0)).insert(db.Box(30000, 30000, 40000, 40000))
    top.insert(db.CellInstArray(child.cell_index(), db.Trans(db.Vector(1000, 1000))))
    ly.write(str(path))
    return path


def _region(ly: db.Layout, l: int, d: int) -> db.Region:
    return db.Region(ly.top_cell().begin_shapes_rec(ly.layer(l, d)))


def _same(a: db.Region, b: db.Region) -> bool:
    return (a ^ b).is_empty()


def _boxes(*boxes) -> db.Region:
    reg = db.Region()
    for box in boxes:
        reg.insert(db.Box(*box))
    return reg


def _control_line(rule: str, n: int, description: str) -> str:
    return (f"  {rule}: {n} on the empty control, not a whole-die fill or coverage rule"
            f"  -- {description}\n")


def _deck(drc, monkeypatch, tmp_path, art, ctl, ctl_desc=None):
    """Stand in for two deck runs: the first answers ``art``, the control's
    answers ``ctl``. Returns the macro and what the runner asked for."""
    reports = iter([(Counter(art), DESC), (Counter(ctl), ctl_desc or DESC)])
    calls = []

    def run_deck(deck, gds, report, switches=()):
        calls.append((deck, gds, report, switches))
        return next(reports)

    monkeypatch.setattr(drc, "run_deck", run_deck)
    gds = _artwork(tmp_path / "art.gds").resolve()
    monkeypatch.setattr(sys, "argv", ["pdk_drc.py", str(gds)])
    monkeypatch.setenv("PDK_ROOT", str(tmp_path))
    return gds, calls


def test_die_rules_are_the_nine_documented_ones(drc):
    assert drc.DIE_RULES == DIE_RULES


@pytest.mark.parametrize("rule", sorted(DIE_RULES))
def test_die_rule_counts_only_above_the_control(drc, rule):
    assert drc.verdict(Counter({rule: 3}), Counter({rule: 1})) == (Counter({rule: 2}), [])


def test_die_rule_the_control_does_not_trip_counts_in_full(drc):
    assert drc.verdict(Counter({"DCF.1a": 1}), Counter()) == (Counter({"DCF.1a": 1}), [])


def test_artwork_rule_the_control_does_not_trip_counts_in_full(drc):
    assert drc.verdict(Counter({"M1.2a": 4}), Counter()) == (Counter({"M1.2a": 4}), [])


@pytest.mark.parametrize("rule", [OTHER, "M1.2a", "MT.1", "MT.4", "PL.7_LV", "DCF.2b"])
def test_other_rule_on_both_counts_in_full_even_when_equal(drc, rule):
    assert drc.verdict(Counter({rule: 2}), Counter({rule: 2})) == (Counter({rule: 2}), [rule])


def test_other_rule_only_on_the_control_is_unexpected(drc):
    assert drc.verdict(Counter(), Counter({"M1.2a": 1, OTHER: 1})) == (Counter(), ["M1.2a", OTHER])


def test_control_that_explains_everything_leaves_nothing(drc):
    ctl = Counter({rule: 1 for rule in DIE_RULES})
    assert drc.verdict(ctl, ctl) == (Counter(), [])


def test_zero_counts_are_not_findings(drc):
    assert drc.verdict(Counter({"M1.2a": 0, "M1.4": 0}), Counter({"M1.2a": 0, OTHER: 0})) == (Counter(), [])


def test_mixed_verdict_keeps_each_kind_apart(drc):
    art = Counter({"M1.4": 1, "M2.4": 3, "DCF.1b": 1, "M1.2a": 5, OTHER: 1})
    ctl = Counter({"M1.4": 1, "M2.4": 1, "DCF.1b": 1, OTHER: 1})
    hard, unexpected = drc.verdict(art, ctl)
    assert hard == Counter({"M2.4": 2, "M1.2a": 5, OTHER: 1})
    assert unexpected == [OTHER]
    assert sum(hard.values()) == 8


@pytest.mark.parametrize("quote", ["", "'"])
def test_read_report_counts_items_and_unwraps_descriptions(drc, tmp_path, quote):
    counts, desc = drc.read_report(_lyrdb(tmp_path / "art.drc.lyrdb", quote))
    assert counts == Counter({"M1.2a": 2, "M1.4": 1})
    assert desc == {
        "M1.4": "M1.4 : Metal1 coverage over the entire die shall be >30%",
        "M1.2a": "M1.2a : min. metal1 spacing : 0.23µm",
        "MT.3": "MT.3 : MetalTop coverage over the entire die shall be >30%",
        "CO.9": "",
    }


def test_read_report_with_no_items_is_empty(drc, tmp_path):
    counts, desc = drc.read_report(_lyrdb(tmp_path / "art.drc.lyrdb", items=()))
    assert counts == Counter()
    assert "M1.4" in desc


def test_run_deck_parses_the_report_the_cli_wrote(drc, tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        _lyrdb(tmp_path / "art.drc.lyrdb")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    deck, gds, report = tmp_path / "gf180mcu.drc", tmp_path / "art.gds", tmp_path / "art.drc.lyrdb"
    counts, _ = drc.run_deck(deck, gds, report)
    assert counts == Counter({"M1.2a": 2, "M1.4": 1})
    assert seen["cmd"] == ["klayout", "-b", "-zz", "-r", str(deck),
                           "-rd", f"input={gds}", "-rd", f"report={report}",
                           "-rd", "variant=D", "-rd", "run_mode=flat"]


@pytest.mark.parametrize("rc, writes_report", [(1, False), (1, True), (0, False)])
def test_run_deck_fails_unless_the_cli_succeeds_and_reports(drc, tmp_path, monkeypatch, rc, writes_report):
    def fake_run(cmd, **kwargs):
        if writes_report:
            _lyrdb(tmp_path / "art.drc.lyrdb")
        return subprocess.CompletedProcess(cmd, rc)

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(SystemExit, match="DRC run failed on art.gds"):
        drc.run_deck(tmp_path / "gf180mcu.drc", tmp_path / "art.gds", tmp_path / "art.drc.lyrdb")


def test_deck_runs_names_every_deck_with_its_report_and_switches(drc, tmp_path):
    root, report = tmp_path / "pdk", tmp_path / "art.drc.lyrdb"
    assert drc.deck_runs(drc.GF180, root, report) == [(root / drc.DECK, report, ("variant=D",))]
    assert drc.deck_runs(drc.SKY130, root, report) == [(root / drc.SKY130.deck, report, drc.SKY130_SWITCHES)]
    ihp = drc.RUNSETS["sg13g2"]
    runs = drc.deck_runs(ihp, root, report)
    assert [r[0].relative_to(root) for r in runs] == [ihp.deck, *ihp.extra_decks]
    assert [r[1].name for r in runs] == ["art.drc.lyrdb", "art.drc.antenna.lyrdb", "art.drc.density.lyrdb",
                                         "art.drc.sg13g2_maximal.lyrdb"]
    assert len({r[2] for r in runs}) == 1 and runs[0][2][0].startswith("drc_json_default=")


@pytest.mark.parametrize("dbu", [0.001, 0.0005])
def test_control_keeps_only_the_boundary_layers_of_the_top_cell(drc, tmp_path, dbu):
    drc.control_for(_artwork(tmp_path / "art.gds", dbu=dbu), tmp_path / "control.gds")
    ctl = db.Layout()
    ctl.read(str(tmp_path / "control.gds"))
    assert ctl.dbu == dbu
    assert [c.name for c in ctl.top_cells()] == ["art"]
    assert ctl.cells() == 1
    assert {(info.layer, info.datatype) for info in ctl.layer_infos()} == {(0, 0), (152, 5)}
    for layer in (0, 0), (152, 5):
        assert _same(_region(ctl, *layer), _boxes((0, 0, 140000, 10000), (51000, 51000, 61000, 61000)))
    assert ctl.find_layer(34, 0) is None and ctl.find_layer(129, 0) is None


def test_control_skips_a_boundary_layer_the_macro_lacks(drc, tmp_path):
    drc.control_for(_artwork(tmp_path / "art.gds", boundary=((0, 0),)), tmp_path / "control.gds")
    ctl = db.Layout()
    ctl.read(str(tmp_path / "control.gds"))
    assert {(info.layer, info.datatype) for info in ctl.layer_infos()} == {(0, 0)}


def test_main_passes_when_the_control_explains_everything(drc, tmp_path, monkeypatch, capsys):
    ctl = {rule: 1 for rule in DIE_RULES}
    gds, calls = _deck(drc, monkeypatch, tmp_path, ctl, ctl)
    assert drc.main() == 0
    out = capsys.readouterr().out
    assert out.endswith(f"{gds.name}: 0 violation(s) caused by the artwork\n")
    assert ("  also on the empty control (die-level fill and coverage rules): "
            + ", ".join(f"{rule} x1" for rule in sorted(ctl))) in out
    deck = tmp_path / "gf180mcuD/libs.tech/klayout/tech/drc/gf180mcu.drc"
    assert calls[0] == (deck, gds, gds.with_suffix(".drc.lyrdb"), ("variant=D",))
    assert calls[1][0] == deck and calls[1][3] == ("variant=D",)
    assert calls[1][1].name == gds.name and calls[1][1] != gds
    assert calls[1][2].name == "control.lyrdb"


def test_main_fails_on_a_die_rule_above_the_control(drc, tmp_path, monkeypatch, capsys):
    ctl = {rule: 1 for rule in DIE_RULES}
    gds, _ = _deck(drc, monkeypatch, tmp_path, {**ctl, "M2.4": 3}, ctl)
    assert drc.main() == 1
    out = capsys.readouterr().out
    assert "  M2.4: 2  -- M2.4 : whole-die rule\n" in out
    assert f"{gds.name}: 2 violation(s) caused by the artwork\n" in out
    assert "M2.4 x1" in out


def test_main_fails_on_a_rule_the_artwork_and_control_share(drc, tmp_path, monkeypatch, capsys):
    gds, _ = _deck(drc, monkeypatch, tmp_path, {OTHER: 2}, {OTHER: 2})
    assert drc.main() == 1
    out = capsys.readouterr().out
    assert f"  {OTHER}: 2  -- {DESC[OTHER]}\n" in out
    assert _control_line(OTHER, 2, DESC[OTHER]) in out
    assert "also on the empty control" not in out
    assert out.endswith(f"{gds.name}: 2 violation(s) caused by the artwork"
                        ", and 1 unexpected rule(s) on the empty control\n")


def test_main_fails_when_only_the_control_trips_an_unexpected_rule(drc, tmp_path, monkeypatch, capsys):
    art = {rule: 1 for rule in DIE_RULES}
    ctl_desc = {**DESC, "M1.2a": "M1.2a : min. metal1 spacing : 0.23µm"}
    gds, _ = _deck(drc, monkeypatch, tmp_path, art, {**art, "M1.2a": 1}, ctl_desc)
    assert drc.main() == 1
    out = capsys.readouterr().out
    assert _control_line("M1.2a", 1, ctl_desc["M1.2a"]) in out
    assert "M1.2a x1" not in out
    assert out.endswith(f"{gds.name}: 0 violation(s) caused by the artwork"
                        ", and 1 unexpected rule(s) on the empty control\n")


def test_summary_appends_real_inputs_and_both_verdicts(drc, tmp_path, monkeypatch):
    monkeypatch.setattr(drc, "REPO_ROOT", tmp_path)
    metadata = tmp_path / "gf180mcuD/.config/nodeinfo.json"
    metadata.parent.mkdir(parents=True)
    commit = "a" * 40
    metadata.write_text(json.dumps({"commit": {"open_pdks": commit}}))

    def version(cmd, **kwargs):
        assert cmd == ["klayout", "-v"]
        return subprocess.CompletedProcess(cmd, 0, stdout="KLayout 0.30.14\n")

    monkeypatch.setattr(subprocess, "run", version)
    ledger = tmp_path / "results.jsonl"
    for art, ctl, expected_status in [({"M1.4": 2}, {"M1.4": 2}, 0),
                                      ({"M1.4": 3}, {"M1.4": 2, OTHER: 1}, 1)]:
        gds, _ = _deck(drc, monkeypatch, tmp_path, art, ctl)
        sys.argv.extend(["--summary", str(ledger)])
        assert drc.main() == expected_status
        row = json.loads(ledger.read_text().splitlines()[-1])
        assert row == {
            "gds": "art.gds", "sha256": hashlib.sha256(gds.read_bytes()).hexdigest(),
            "top_cell": "art", "variant": "D",
            "deck": "gf180mcuD/libs.tech/klayout/tech/drc/gf180mcu.drc",
            "pdk_commit": commit, "klayout_version": "0.30.14",
            "die_rules": sorted(DIE_RULES),
            "artwork_counts": {**dict.fromkeys(DIE_RULES, 0), **art},
            "control_counts": {**dict.fromkeys(DIE_RULES, 0), **ctl},
            "artwork_violations": expected_status,
            "unexpected_control_rules": [OTHER] if expected_status else [],
            "verdict": "failed" if expected_status else "clean",
        }
    assert [json.loads(line)["verdict"] for line in ledger.read_text().splitlines()] == ["clean", "failed"]


def test_check_records_uses_latest_result_for_current_inputs(tmp_path, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from check_drc_records import check_records

    path = "art/owl/build/art.gds"
    gds = tmp_path / path
    gds.parent.mkdir(parents=True)
    gds.write_bytes(b"committed macro")
    pins = {"PDK_COMMIT": "a" * 40, "KLAYOUT_VERSION": "0.30.14"}
    workflow = tmp_path / ".github/workflows/ci.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(json.dumps({"env": pins}))
    ledger = tmp_path / "layout/pdk-drc.jsonl"
    ledger.parent.mkdir()
    row = {
        "gds": path, "sha256": hashlib.sha256(gds.read_bytes()).hexdigest(),
        "pdk_commit": pins["PDK_COMMIT"], "klayout_version": pins["KLAYOUT_VERSION"],
        "deck": "gf180mcuD/libs.tech/klayout/tech/drc/gf180mcu.drc", "variant": "D",
        "top_cell": "art", "die_rules": sorted(DIE_RULES),
        "artwork_counts": dict.fromkeys(DIE_RULES, 0), "control_counts": dict.fromkeys(DIE_RULES, 0),
        "verdict": "clean", "artwork_violations": 0, "unexpected_control_rules": [],
    }

    def rejected():
        assert check_records(tmp_path) == 1
        assert path in capsys.readouterr().err

    rejected()  # No ledger.
    for change in [{"gds": "art/other/build/art.gds"}, {"pdk_commit": "b" * 40},
                   {"klayout_version": "0.30.12"}, {"control_counts": {}},
                   {"artwork_counts": {**row["artwork_counts"], "M1.4": 1}},
                   {"control_counts": {**row["control_counts"], OTHER: 1}}]:
        ledger.write_text(json.dumps({**row, **change}) + "\n")
        rejected()
    ledger.write_text(json.dumps(row) + "\n")
    assert check_records(tmp_path) == 0
    gds.write_bytes(b"rebuilt")
    rejected()
    gds.write_bytes(b"committed macro")
    with ledger.open("a") as fp:
        fp.write(json.dumps({**row, "verdict": "failed"}) + "\n")
    rejected()  # An earlier clean entry cannot mask a later failed run.


@pytest.mark.parametrize("name, count", [("sg13g2", 9), ("sg13cmos5l", 7)])
def test_ihp_empty_control_is_specific_to_its_metal_stack(drc, name, count):
    rules = drc.RUNSETS[name].die_rules
    assert len(rules) == count
    assert ("M5.j" in rules) == ("TM2.c" in rules) == (name == "sg13g2")
    control = dict.fromkeys(rules, 1)
    assert drc.verdict(control, control, rules) == ({}, [])
    assert drc.verdict({**control, "M1.j": 2}, control, rules) == ({"M1.j": 1}, [])
    for rule in ("M1.a", "M1Fil.h", "DCF.1a"):
        assert drc.verdict({rule: 1}, {rule: 1}, rules) == ({rule: 1}, [rule])


def test_ihp_control_preserves_the_ihp_outline_and_fill_exclusion(drc, tmp_path):
    gds = _artwork(tmp_path / "art.gds", boundary=((189, 0), (160, 0)))
    out = tmp_path / "control.gds"
    with pytest.raises(ValueError, match="missing gf180mcuD PR boundary"):
        drc.control_for(gds, out)
    drc.control_for(gds, out, "sg13g2")
    ctl = db.Layout()
    ctl.read(str(out))
    assert {(info.layer, info.datatype) for info in ctl.layer_infos()} == {(189, 0), (160, 0)}
    for layer in (189, 160):
        assert _same(_region(ctl, layer, 0), _boxes((0, 0, 140000, 10000), (51000, 51000, 61000, 61000)))


def test_cmos5l_owl_control_copies_just_the_outline_and_both_markers(drc, tmp_path):
    owl = drc.REPO_ROOT / "art/owl/build/sg13cmos5l_owl.gds"
    out = tmp_path / "control.gds"
    drc.control_for(owl, out, "sg13cmos5l")
    art, ctl = db.Layout(), db.Layout()
    art.read(str(owl))
    ctl.read(str(out))
    layers = {(189, 0), (10, 23), (30, 23)}
    assert {(info.layer, info.datatype) for info in ctl.layer_infos()} == layers
    for pair in layers:
        assert _same(_region(ctl, *pair), _region(art, *pair))


SKY130_FILL_BLOCKS = {(layer, 98) for layer in range(67, 73)}
SKY130_BOUNDARY = ((235, 4), *sorted(SKY130_FILL_BLOCKS))


def _sky130_deck(drc, monkeypatch, tmp_path, found):
    """Stand in for the sky130 deck on a GDS whose report names the process:
    the artwork's run answers ``found`` and the control's nothing. Returns the
    macro and what the runner asked for; ``--summary`` writes a live row."""
    calls = []

    def run_deck(deck, gds, report, switches=()):
        calls.append((deck, gds, report, switches))
        _lyrdb(report, items=found if len(calls) == 1 else ())  # the control is clean
        return drc.read_report(report)

    monkeypatch.setattr(drc, "run_deck", run_deck)
    steps = tmp_path / "art/sky130/build/steps.gds"
    steps.parent.mkdir(parents=True)
    gds = _artwork(steps, boundary=SKY130_BOUNDARY).resolve()
    gds.with_suffix(".json").write_text(json.dumps({"process": "sky130A"}))
    monkeypatch.setattr(drc, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["pdk_drc.py", str(gds), "--summary", str(tmp_path / "live.jsonl")])
    return gds, calls


def test_sky130_takes_the_whole_deck_and_excuses_nothing(drc):
    runset = drc.SKY130
    assert drc.RUNSETS["sky130A"] is runset and runset.die_rules == frozenset()
    assert runset.deck == Path("mpw_precheck/checks/tech-files/sky130A_mr.drc") and runset.extra_decks == ()
    assert runset.deck_fields() == {"deck": "mpw_precheck/checks/tech-files/sky130A_mr.drc", "variant": "A",
                                    "switches": list(drc.SKY130_SWITCHES)}
    assert {"beol=true", "offgrid=true", "feol=true", "floating_met=false"} <= set(runset.switches)
    for rule in ("m1.1", "m1.3ab", "m3_OFFGRID", "m2_angle", "M1.4"):
        assert drc.verdict({rule: 1}, {rule: 1}, runset.die_rules) == ({rule: 1}, [rule])
        assert drc.verdict({rule: 2}, {rule: 1}, runset.die_rules) == ({rule: 2}, [rule])
    assert drc.verdict(Counter(), Counter()) == (Counter(), [])


def test_sky130_control_preserves_the_outline_and_every_fill_block(drc, tmp_path):
    gds = _artwork(tmp_path / "art.gds", boundary=SKY130_BOUNDARY)
    out = tmp_path / "control.gds"
    with pytest.raises(ValueError, match="missing gf180mcuD PR boundary"):
        drc.control_for(gds, out)
    drc.control_for(gds, out, "sky130A")
    ctl = db.Layout()
    ctl.read(str(out))
    assert {(info.layer, info.datatype) for info in ctl.layer_infos()} == set(SKY130_BOUNDARY)
    for layer, datatype in SKY130_BOUNDARY:
        assert _same(_region(ctl, layer, datatype),
                     _boxes((0, 0, 140000, 10000), (51000, 51000, 61000, 61000)))
    assert ctl.find_layer(34, 0) is None and ctl.find_layer(68, 20) is None


def test_sky130_run_passes_the_switches_and_binds_the_record_to_the_checkout(drc, tmp_path, monkeypatch):
    root = tmp_path / "sky130"
    deck = root / drc.SKY130.deck
    deck.parent.mkdir(parents=True)
    deck.write_text("# the deck, as committed\n")

    def git(*args):  # through Popen: the fixture's stand-in answers subprocess.run
        proc = subprocess.Popen(["git", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        out, err = proc.communicate()
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, ["git", *args], out, err)
        return out

    repo = ["-C", str(root / "mpw_precheck")]
    git("init", "-q", str(root / "mpw_precheck"))
    git(*repo, "add", "checks")
    git(*repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "deck")
    head = git(*repo, "rev-parse", "HEAD").strip()
    monkeypatch.setenv("SKY130_PDK_ROOT", str(root))

    def version_or_git(cmd, **kwargs):
        assert cmd[0] in ("klayout", "git"), cmd
        return subprocess.CompletedProcess(cmd, 0, stdout="KLayout 0.30.14\n" if cmd[0] == "klayout" else git(*cmd[1:]))

    monkeypatch.setattr(subprocess, "run", version_or_git)
    gds, calls = _sky130_deck(drc, monkeypatch, tmp_path, ("m1.3ab",))
    assert drc.main() == 1
    row = json.loads((tmp_path / "live.jsonl").read_text().strip().splitlines()[-1])
    assert row["verdict"] == "failed" and row["artwork_violations"] == 1
    assert row["pdk_commit"] == head and row["klayout_version"] == "0.30.14"
    assert (row["deck"], row["variant"], row["switches"]) == (
        "mpw_precheck/checks/tech-files/sky130A_mr.drc", "A", list(drc.SKY130_SWITCHES))
    assert row["die_rules"] == [] and row["artwork_counts"] == {"m1.3ab": 1} and row["control_counts"] == {}
    assert len(calls) == 2 and {c[3] for c in calls} == {drc.SKY130_SWITCHES}
    assert calls[0][0] == deck and calls[0][1] == gds and calls[0][2] == gds.with_suffix(".drc.lyrdb")
    assert calls[1][0] == deck and calls[1][1].name == gds.name and calls[1][1] != gds
    assert calls[1][2].name == "control.lyrdb"
    deck.write_text("# edited after commit\n")
    with pytest.raises(subprocess.CalledProcessError):
        drc.summary_inputs(gds, root, drc.SKY130)
