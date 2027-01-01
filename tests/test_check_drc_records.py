"""The committed DRC ledger, checked offline and against a live deck run's
``--summary`` rows, without the ``klayout`` CLI, the ``klayout`` package or a
PDK: a ledger is JSON Lines and the comparison is pure."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
OTHER = "pr_bndry_ACUTE"


@pytest.fixture
def records(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import check_drc_records

    return check_drc_records


def _row(path="art/owl/build/art.gds", **changes):
    row = {
        "gds": path, "sha256": "a" * 64, "pdk_commit": "b" * 40, "klayout_version": "0.30.14",
        "deck": "gf180mcuD/libs.tech/klayout/tech/drc/gf180mcu.drc", "variant": "D",
        "top_cell": "art", "die_rules": ["M1.4", "M2.4"],
        "artwork_counts": {"M1.4": 1, "M2.4": 1}, "control_counts": {"M1.4": 1, "M2.4": 1},
        "artwork_violations": 0, "unexpected_control_rules": [], "verdict": "clean",
    }
    return {**row, **changes}


def _ledger(path: Path, *rows) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / "check_drc_records.py"), *args],
                          check=False, capture_output=True, text=True)


def test_compare_live_accepts_a_row_that_repeats_the_record(records):
    row = _row()
    reordered = dict(reversed(list(row["artwork_counts"].items())))
    assert records.compare_live(row, {**row, "artwork_counts": reordered}) == []


@pytest.mark.parametrize("field, now", [
    ("top_cell", "gf180_chip_art__art"), ("deck", "gf180mcu_lvs.drc"), ("variant", "C"),
    ("verdict", "failed"), ("artwork_violations", 1), ("unexpected_control_rules", [OTHER]),
])
def test_compare_live_names_the_field_that_drifted(records, field, now):
    row = _row()
    assert records.compare_live(row, {**row, field: now}) == [
        f"{row['gds']}: {field} differs (committed {row[field]!r}, live {now!r})"]


def test_compare_live_counts_a_field_the_record_lacks_as_drifted(records):
    row = _row()
    del row["top_cell"]
    assert records.compare_live(row, _row()) == [
        f"{row['gds']}: top_cell differs (committed None, live 'art')"]


def _sky130_row(records, **changes):
    """A clean sky130A record, which has no die rule and no finding to count."""
    runset = records.runset_for(Path("steps.gds"), "sky130A")
    return _row("art/steps/build/steps.gds", **{
        **runset.deck_fields(), "die_rules": [], "artwork_counts": {}, "control_counts": {}, **changes})


@pytest.mark.parametrize("was, now", [
    ("offgrid=true", "offgrid=false"), ("seal=false", "seal=true"), ("sram_exclude=false", "sram_exclude=true"),
    ("seal=false", None),
])
def test_check_live_rejects_other_sky130_switches_with_identical_counts(records, tmp_path, capsys, was, now):
    row = _sky130_row(records)
    assert was in row["switches"]
    switches = [now if value == was else value for value in row["switches"] if value != was or now]
    ledger = _ledger(tmp_path / "pdk-drc.jsonl", row)
    assert records.check_live(ledger, _ledger(tmp_path / "same.jsonl", row)) == 0
    assert records.check_live(ledger, _ledger(tmp_path / "live.jsonl", {**row, "switches": switches})) == 1
    assert capsys.readouterr().err.splitlines() == [
        f"{row['gds']}: switches differs (committed {row['switches']!r}, live {switches!r})"]


@pytest.mark.parametrize("lacking", ["committed", "live"])
def test_check_live_rejects_a_sky130_row_without_its_switches(records, tmp_path, lacking):
    row = _sky130_row(records)
    bare = {key: value for key, value in row.items() if key != "switches"}
    committed, live = (bare, row) if lacking == "committed" else (row, bare)
    assert records.check_live(_ledger(tmp_path / "pdk-drc.jsonl", committed),
                              _ledger(tmp_path / "live.jsonl", live)) == 1


def test_every_field_a_runset_records_is_compared_live(records):
    assert {"deck", "variant", "extra_decks", "switches"} <= set(records.COMPARED)


def test_clean_record_rejects_switches_the_runset_does_not_record(records):
    counts = dict.fromkeys(records.GF180.die_rules, 1)
    row = _row(die_rules=sorted(counts), artwork_counts=counts, control_counts=counts)
    assert records.clean_record(row)
    assert not records.clean_record({**row, "switches": ["seal=true"]})


@pytest.mark.parametrize("field", ["artwork_counts", "control_counts"])
def test_compare_live_shows_only_the_rules_whose_counts_differ(records, field):
    row = _row(**{field: {"M1.4": 1, "M2.4": 1, OTHER: 0}})
    live = {**row, field: {"M1.4": 1, "M2.4": 3}}
    assert records.compare_live(row, live) == [
        f"{row['gds']}: {field} differs (committed {{'M2.4': 1, {OTHER!r}: 0}}, live {{'M2.4': 3}})"]


def test_compare_live_reports_every_drifted_field(records):
    row = _row()
    live = {**row, "top_cell": "top", "artwork_counts": {"M1.4": 1, "M2.4": 3}}
    assert records.compare_live(row, live) == [
        f"{row['gds']}: top_cell differs (committed 'art', live 'top')",
        f"{row['gds']}: artwork_counts differs (committed {{'M2.4': 1}}, live {{'M2.4': 3}})",
    ]


def test_compare_live_without_a_committed_record_names_the_key(records):
    row = _row()
    assert records.compare_live(None, row) == [
        f"{row['gds']}: no committed DRC record for SHA-256 {'a' * 64}, "
        "PDK commit " + "b" * 40 + " and KLayout 0.30.14"]


def test_check_live_passes_when_the_live_rows_repeat_the_ledger(records, tmp_path, capsys):
    rows = [_row(), _row("art/owl/build/other.gds", sha256="c" * 64)]
    ledger = _ledger(tmp_path / "pdk-drc.jsonl", *rows)
    live = _ledger(tmp_path / "live.jsonl", *reversed(rows))
    before = ledger.read_bytes(), live.read_bytes()
    assert records.check_live(ledger, live) == 0
    assert capsys.readouterr().err == ""
    assert (ledger.read_bytes(), live.read_bytes()) == before


def test_check_live_fails_naming_the_gds_and_the_rule_whose_count_drifted(records, tmp_path, capsys):
    good, drifted = _row("art/owl/build/good.gds"), _row()
    ledger = _ledger(tmp_path / "pdk-drc.jsonl", good, drifted)
    live = _ledger(tmp_path / "live.jsonl", good, {**drifted, "control_counts": {"M1.4": 1, "M2.4": 2}})
    assert records.check_live(ledger, live) == 1
    assert capsys.readouterr().err.splitlines() == [
        f"{drifted['gds']}: control_counts differs (committed {{'M2.4': 1}}, live {{'M2.4': 2}})"]


def test_check_live_compares_against_the_latest_committed_row_for_the_key(records, tmp_path):
    old, new = _row(artwork_counts={"M1.4": 1, "M2.4": 0}), _row()
    ledger = _ledger(tmp_path / "pdk-drc.jsonl", old, new)
    assert records.check_live(ledger, _ledger(tmp_path / "new.jsonl", new)) == 0
    assert records.check_live(ledger, _ledger(tmp_path / "old.jsonl", old)) == 1


@pytest.mark.parametrize("change", [
    {"gds": "art/owl/build/other.gds"}, {"sha256": "c" * 64}, {"pdk_commit": "d" * 40},
    {"klayout_version": "0.30.12"},
])
def test_check_live_fails_when_no_committed_row_matches_the_live_key(records, tmp_path, capsys, change):
    ledger = _ledger(tmp_path / "pdk-drc.jsonl", _row())
    orphan = _row(**change)
    assert records.check_live(ledger, _ledger(tmp_path / "live.jsonl", orphan)) == 1
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1
    for part in (orphan["gds"], orphan["sha256"], orphan["pdk_commit"], orphan["klayout_version"]):
        assert part in err


@pytest.mark.parametrize("which", ["ledger", "live"])
def test_check_live_reports_a_line_that_is_not_a_record(records, tmp_path, capsys, which):
    ledger = _ledger(tmp_path / "pdk-drc.jsonl", _row())
    live = _ledger(tmp_path / "live.jsonl", _row())
    broken = {"ledger": ledger, "live": live}[which]
    broken.write_text(broken.read_text(encoding="utf-8") + "{not json\n", encoding="utf-8")
    assert records.check_live(ledger, live) == 1
    assert capsys.readouterr().err.startswith(f"{broken}:2: invalid record (")


@pytest.mark.parametrize("exists", [True, False])
def test_check_live_fails_when_there_is_no_live_record_to_compare(records, tmp_path, capsys, exists):
    ledger = _ledger(tmp_path / "pdk-drc.jsonl", _row())
    live = tmp_path / "live.jsonl"
    if exists:
        live.write_text("", encoding="utf-8")
    assert records.check_live(ledger, live) == 1
    assert capsys.readouterr().err == f"{live}: no live DRC records to compare\n"


def test_macro_inputs_names_each_committed_gds_by_its_relative_path_and_bytes(records, tmp_path):
    names = ["art/owl/build/b.gds", "art/owl/build/a.gds", "art/deepai/build/c.gds"]
    others = ["art/owl/build/a.json", "art/owl/a.gds", "art/owl/build/deep/d.gds"]
    for name in names + others:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(name.encode())
    assert list(records.macro_inputs(tmp_path)) == [
        (tmp_path / name, name, hashlib.sha256(name.encode()).hexdigest()) for name in sorted(names)]
    assert list(records.macro_inputs(tmp_path / "nowhere")) == []


def test_cli_without_flags_still_checks_the_ledger_offline():
    proc = _cli()
    assert (proc.returncode, proc.stderr) == (0, "")


def test_cli_live_accepts_a_copy_of_the_ledger_then_names_a_hand_edited_count(tmp_path):
    ledger = REPO / "layout/pdk-drc.jsonl"
    before = ledger.read_bytes()
    live = tmp_path / "live-drc.jsonl"
    live.write_bytes(before)
    proc = _cli("--live", str(live))
    assert (proc.returncode, proc.stderr) == (0, "")

    row = json.loads(before.splitlines()[0])
    rule = next(iter(row["artwork_counts"]))
    edited = row["artwork_counts"][rule] + 1
    live.write_text(json.dumps({**row, "artwork_counts": {**row["artwork_counts"], rule: edited}}) + "\n",
                    encoding="utf-8")
    proc = _cli("--live", str(live))
    assert proc.returncode == 1
    assert proc.stderr.splitlines() == [
        (f"{row['gds']}: artwork_counts differs (committed {{'{rule}': {edited - 1}}}, "
         f"live {{'{rule}': {edited}}})")]
    assert ledger.read_bytes() == before


@pytest.mark.parametrize("process", ["sg13g2", "sg13cmos5l"])
def test_ihp_record_requires_its_own_suite_pin_and_input_bytes(records, tmp_path, process):
    gds = tmp_path / "art/steps/build/steps.gds"
    gds.parent.mkdir(parents=True)
    gds.write_bytes(b"test macro")
    gds.with_suffix(".json").write_text(json.dumps({"process": process}))
    runset = records.runset_for(gds)
    pins = {"PDK_COMMIT": "a" * 40, "IHP_PDK_COMMIT": "b" * 40, "KLAYOUT_VERSION": "0.30.14"}
    workflow = tmp_path / ".github/workflows/ci.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(json.dumps({"env": pins}))
    counts = dict.fromkeys(runset.die_rules, 1)
    row = _row(path="art/steps/build/steps.gds", top_cell="steps",
               sha256=hashlib.sha256(gds.read_bytes()).hexdigest(), **runset.deck_fields(),
               die_rules=sorted(runset.die_rules), artwork_counts=counts, control_counts=counts)
    ledger = tmp_path / records.LEDGER
    assert records.check_records(tmp_path) == 1
    _ledger(ledger, row)
    assert records.check_records(tmp_path) == 0
    for change in ({"pdk_commit": pins["PDK_COMMIT"]}, {"sha256": "c" * 64},
                   {"extra_decks": []}, records.GF180.deck_fields(),
                   {"control_counts": {**counts, "M1.a": 1}}):
        _ledger(ledger, {**row, **change})
        assert records.check_records(tmp_path) == 1
