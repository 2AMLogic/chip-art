#!/usr/bin/env python3
"""State what the PDK DRC runs behind layout/pdk-drc.jsonl cover, macro by macro.

    scripts/drc_coverage.py > spec/drc-coverage.json   # after scripts/pdk_drc.py on every macro
    scripts/drc_coverage.py --check                    # what CI runs

This reads the reports scripts/pdk_drc.py left beside the committed GDS and the
installed decks (the same *_ROOT variables). For each process the record holds:

- ``deck_scope`` gives the reviewed manual revision, sections and exclusions
  from spec/drc-scope.yaml. A deck scan alone cannot find an uncoded rule.
- the SHA-256 of every deck file, and the arguments every deck is given;
- ``rules``: by name, the rules every macro's report of that deck lists;
- ``rules_only_on_a_finding``: rules the deck evaluates but lists only when
  they fail, density limits for example. Their absence from a report is a pass;
- ``rules_not_run``: the other rules the source names and no report lists, by
  the reason NOT_RUN gives. A rule without a reason is an error;
- ``macros``: for each GDS, its hash, its verdict in the ledger, its layers,
  those the deck source gives no rule or only enumerates, and for each deck the
  number of rules its report lists, the SHA-256 of their sorted names, and any
  that not every macro's report lists.

Reports of one deck may differ only in rules listed on a finding, and each must
name its macro's top cell.

A name the source builds from a variable, one rule per metal for example, is
kept as written there. ``rules`` has the actual names, so losing the rule of one
metal shows even when every report loses it.

The layer fields and ``rules_only_on_a_finding`` are heuristics: they come from
a scan of the deck's source, which does not follow the code. The layer scan
looks for uses of each layer's variable. A deck can also look its variables up
by name while it runs, as the IHP seal-ring rule does with every layer in
layers_def.drc. A layer only such a lookup can reach is listed as enumerated,
not as without rules.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml
from check_drc_records import LEDGER, ci_pins, load_ledger
from klayout import db
from pdk_drc import REPO_ROOT, RUNSETS, Runset, deck_runs, read_report, runset_for

RECORD = Path("spec/drc-coverage.json")
SCOPE = Path("spec/drc-scope.yaml")
OUTPUT = re.compile(r"""\.output\(\s*(['"])(.*?)\1""", re.S)
NUMBERS = re.compile(r"(?:(\w+)\s*=\s*\w+|:(\w+)\s*,\s*|\()\(?\s*(\d+)\s*,\s*(\d+)\s*\)")
WILDCARD = re.compile(r'(\w+)\s*=\s*(?:source\.polygons\(\s*)?"(\d+)/(\d+)"')
ENUMERATION = re.compile(r"\blocal_variable_get\b")
# The IHP density decks' helpers, which create a category only for a violation.
DENSITY_OUTPUT = re.compile(r"""\boutput_(?:global|local)_density_violations?\(\s*\w+,\s*\w+,\s*(['"])(.*?)\1""", re.S)
# A condition on what the deck measured in the layout, not on a switch.
MEASURED = re.compile(r"\b(?:if|elsif)\b.*\b(?:\w*(?:ratio|count|area)|dbu)\b[^&|]*(?:[<>]|!=)")
SEAL_RING = (r"Seal\.l", "runs only when a seal ring is drawn")
NOT_RUN = {
    "gf180mcuD": (
        (r"MT30\..*", "for a 30 kÅ top metal; variant D has 11 kÅ"),
        (r"MIM\..*|ANT\.16_iii_.*_MIMA", "for MIM option A; variant D uses option B"),
        (r"ANT\.16_i+_ANT\.(7|13)|ANT\.16_iii_ANT\.(14_MT|15_V5)_.*",
         "for a sixth metal and its via; variant D has five metals"),
    ),
    "sg13cmos5l": (SEAL_RING,),
    "sg13g2": (SEAL_RING,),
    "sky130A": (
        (r"(ct|via|via2|via4)\.3(_[ab])?", "seal-ring vias; the seal switch is off"),
        (r"m[1-5]\.x", "floating metal; the floating_met switch is off because artwork metal floats by design"),
    ),
}


def deck_sources(runset: Runset, pdk_root: Path) -> list[Path]:
    """Every file the runset's decks are made of: the deck itself or, for a
    deck split into files, its directory's, and the rule values it is given."""
    deck = pdk_root / runset.deck
    if not (deck.parent / "rule_decks").is_dir():
        return [deck]
    files = {p for p in deck.parent.rglob("*") if p.suffix in (".drc", ".rb")
             and "testing" not in p.relative_to(deck.parent).parts}
    for _, _, switches in deck_runs(runset, pdk_root, Path("unused.lyrdb")):
        files |= {Path(value) for _, _, value in (s.partition("=") for s in switches) if value.endswith(".json")}
    return sorted(files)


def code(path: Path) -> str:
    """A deck file without its comment lines and log messages."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(ln for ln in lines if not ln.lstrip().startswith(("#", "logger.")))


def form(name: str) -> re.Pattern:
    """The names a rule can have in a report, given its name in the source."""
    return re.compile(".+".join(map(re.escape, re.split(r"#\{.*?\}", name))))


def finding_only(text: str) -> set[str]:
    """The rules the deck lists only when they fail: written by a density helper,
    or inside or under a condition on a measured ratio, count, area or unit."""
    names = {name for _, name in DENSITY_OUTPUT.findall(text)}
    lines = text.splitlines()
    around = []  # the lines the current one is nested in, by indentation
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        while around and around[-1][0] >= indent:
            around.pop()
        output = OUTPUT.search("\n".join(lines[i:i + 3])) if ".output(" in line else None
        if output and (MEASURED.search(line) or around and MEASURED.match(around[-1][1])):
            names.add(output[2])
        around.append((indent, line.strip()))
    return names


def missing_rules(text: str, listed: set[str]) -> set[str]:
    """The rules the source names that no report lists."""
    named = {name for pattern in (OUTPUT, DENSITY_OUTPUT) for _, name in pattern.findall(text)}
    return {name for name in named if not any(map(form(name).fullmatch, listed))}


def not_run(process: str, missing: set[str], on_a_finding: set[str]) -> dict[str, list[str]]:
    """The missing rules that did not run, by reason. One listed only on a
    finding needs none: it ran and passed."""
    skipped = {why: sorted(name for name in missing if re.fullmatch(pattern, name)) for pattern, why in NOT_RUN[process]}
    if unexplained := missing.difference(on_a_finding, *skipped.values()):
        raise ValueError(f"{process}: no report lists {sorted(unexplained)}, and NOT_RUN gives no reason")
    return skipped


def named_layers(text: str) -> list[tuple[str, tuple[int, int]]]:
    """Each name the deck reads a layer into, with the layer."""
    names = [(a or b, (int(n), int(d))) for a, b, n, d in NUMBERS.findall(text)]
    names += [(name, (int(n), int(d))) for name, n, d in WILDCARD.findall(text)]
    return [(name, layer) for name, layer in names if name]


def used_layers(text: str) -> set[tuple[int, int]]:
    """The layers the deck reads into a name that something other than a
    shape count goes on to use."""
    return {layer for name, layer in named_layers(text)
            if re.search(rf"(?<![\w:]){name}\b(?!\s*=[^=]|\.count\b)", text)}


def enumerated_layers(text: str) -> set[tuple[int, int]]:
    """The layers a rule may reach without naming them: every layer the deck
    reads into a name, if it looks variables up by name while it runs."""
    return {layer for _, layer in named_layers(text)} if ENUMERATION.search(text) else set()


def stream_layers(gds: Path) -> set[tuple[int, int]]:
    layout = db.Layout()
    layout.read(str(gds))
    top = layout.top_cell()
    return {(info.layer, info.datatype) for index, info in zip(layout.layer_indexes(), layout.layer_infos())
            if not top.begin_shapes_rec(index).at_end()}


def rules_by_deck(runset: Runset, macros: list[Path], pdk_root: Path, on_a_finding=frozenset()) -> dict[str, dict]:
    """The rules each macro's report of each deck lists. Two macros' reports of
    a deck may differ only in rules it lists on a finding."""
    decks = {}
    for gds in macros:
        for deck, report, _ in deck_runs(runset, pdk_root, gds.with_suffix(".drc.lyrdb")):
            if (cell := ET.parse(report).getroot().findtext("top-cell")) != gds.stem:
                raise ValueError(f"{report}: for top cell {cell}, not {gds.stem}")
            reports = decks.setdefault(deck.name, {})
            reports[gds] = set(read_report(report)[1])
            differ = reports[gds] ^ next(iter(reports.values()))
            if differ := {rule for rule in differ if not any(form(name).fullmatch(rule) for name in on_a_finding)}:
                raise ValueError(f"{report}: {sorted(differ)} not listed for every macro")
    return decks


def in_every_report(reports: dict[Path, set[str]]) -> list[str]:
    return sorted(set.intersection(*reports.values()))


def report_entry(rules: set[str], common: list[str]) -> dict:
    return {"rules": len(rules), "sha256": hashlib.sha256("\n".join(sorted(rules)).encode()).hexdigest(),
            "not_in_every_report": sorted(rules - set(common))}


def layer_names(layers: set[tuple[int, int]]) -> list[str]:
    return [f"{n}/{d}" for n, d in sorted(layers)]


def check_scope(process: str, scope: dict, row: dict) -> None:
    """Bind the manual comparison to the reviewed deck inputs, even when
    regenerating the record. Only unconditional report names serve as examples."""
    where = f"{SCOPE}: {process}"
    manual = scope.get("manual") if isinstance(scope, dict) else None
    if not isinstance(manual, str) or not re.fullmatch(r"https://github.com/[^/]+/[^/]+/(blob|tree)/[0-9a-f]{40}/.+", manual):
        raise ValueError(f"{where}: expected a manual link pinned to a full commit")
    inputs = {key: row[key] for key in ("pdk_commit", "deck_sha256", "deck_arguments")}
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    if scope.get("reviewed_sha256") != digest:
        raise ValueError(f"{where}: review the scope against the changed deck inputs (SHA-256 {digest})")

    exclusions = scope.get("exclusions")
    if not isinstance(exclusions, dict) or not exclusions or not all(exclusions.values()):
        raise ValueError(f"{where}: missing manual exclusions")
    sections = scope.get("sections")
    if not isinstance(sections, dict) or sections.keys() != row["rules"].keys():
        raise ValueError(f"{where}: expected sections for exactly {sorted(row['rules'])}")
    for deck, chapters in sections.items():
        if not isinstance(chapters, dict) or not chapters or not all(chapters):
            raise ValueError(f"{where}: no manual sections for {deck}")
        for chapter, examples in chapters.items():
            if not isinstance(examples, list) or not examples or any(r not in row["rules"][deck] for r in examples):
                raise ValueError(f"{where}: {deck}: {chapter}: expected examples from every report, got {examples}")


def coverage(runset: Runset, macros: list[Path], pdk_root: Path, ledger: dict) -> dict:
    sources = deck_sources(runset, pdk_root)
    text = "\n".join(map(code, sources))
    used, enumerated = used_layers(text), enumerated_layers(text)
    on_a_finding = finding_only(text)
    decks = rules_by_deck(runset, macros, pdk_root, on_a_finding)
    common = {deck: in_every_report(reports) for deck, reports in decks.items()}
    skipped = not_run(runset.name, missing_rules(text, set().union(*(r for d in decks.values() for r in d.values()))),
                      on_a_finding)
    _, _, switches = deck_runs(runset, pdk_root, Path("unused.lyrdb"))[0]
    pins = ci_pins(REPO_ROOT, runset)
    entries = {}
    for gds in macros:
        path, digest = gds.relative_to(REPO_ROOT).as_posix(), hashlib.sha256(gds.read_bytes()).hexdigest()
        row = ledger[path, digest, pins["pdk_commit"], pins["klayout_version"]]
        layers = stream_layers(gds)
        entries[path] = {
            "sha256": digest, "verdict": row["verdict"], "artwork_violations": row["artwork_violations"],
            "layers": layer_names(layers),
            "layers_without_rules": layer_names(layers - used - enumerated),
            "layers_only_enumerated": layer_names((layers - used) & enumerated),
            "reports": {deck: report_entry(reports[gds], common[deck]) for deck, reports in decks.items()},
        }
    return {
        **pins, **runset.deck_fields(),
        "deck_sha256": {p.relative_to(pdk_root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        "deck_arguments": [value.replace(f"{pdk_root}/", "") for value in (*switches, "run_mode=flat")],
        "rules": common,
        "rules_only_on_a_finding": sorted(on_a_finding.difference(*skipped.values())),
        "rules_not_run": skipped,
        "macros": entries,
    }


def render(record: dict) -> str:
    """The record as JSON, with each list of names wrapped instead of one per line."""
    def wrap(match):
        indent = match[1]
        names = textwrap.fill(" ".join(match[2].split()), 118, initial_indent=indent, subsequent_indent=indent,
                              break_long_words=False, break_on_hyphens=False)
        return f"[\n{names}\n{match[3]}]"

    return re.sub(r'\[\n( +)("[^\[\]]*")\n( *)\]', wrap, json.dumps(record, indent=2, ensure_ascii=False)) + "\n"


def differences(committed, live, where: str) -> list[str]:
    """One line per place where a live record departs from the committed one."""
    if isinstance(committed, dict) and isinstance(live, dict):
        return [line for key in {**committed, **live}
                for line in differences(committed.get(key), live.get(key), f"{where}: {key}")]
    if committed == live:
        return []
    if isinstance(committed, list) and isinstance(live, list):
        lost, new = [x for x in committed if x not in live], [x for x in live if x not in committed]
        return [f"{where}: only committed {lost}, only live {new}"]
    return [f"{where}: committed {committed!r}, live {live!r}"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Derive the coverage of the PDK DRC runs.")
    parser.add_argument("--check", action="store_true", help=f"compare with {RECORD} instead of printing")
    args = parser.parse_args()
    ledger = load_ledger(REPO_ROOT / LEDGER)
    if ledger is None:
        return 1
    scopes = yaml.safe_load((REPO_ROOT / SCOPE).read_text(encoding="utf-8"))
    if not isinstance(scopes, dict) or scopes.keys() != RUNSETS.keys():
        print(f"{SCOPE}: expected manual comparisons for exactly {sorted(RUNSETS)}", file=sys.stderr)
        return 1
    macros = sorted(REPO_ROOT.glob("art/*/build/*.gds"))
    found = {}
    for name, runset in sorted(RUNSETS.items()):
        root = Path(os.environ[runset.pdk_env + "_ROOT"]).expanduser().resolve()
        row = coverage(runset, [gds for gds in macros if runset_for(gds) == runset], root, ledger)
        scope = scopes[name]
        try:
            check_scope(name, scope, row)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        found[name] = {"deck_scope": scope, **row}
    if not args.check:
        print(render(found), end="")
        return 0
    committed = json.loads((REPO_ROOT / RECORD).read_text(encoding="utf-8"))
    wrong = differences(committed, found, str(RECORD))
    print("\n".join(wrong) or f"{RECORD} matches the deck runs", file=sys.stderr if wrong else sys.stdout)
    return int(bool(wrong))


if __name__ == "__main__":
    sys.exit(main())
