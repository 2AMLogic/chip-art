#!/usr/bin/env python3
"""State what the PDK DRC runs behind layout/pdk-drc.jsonl cover.

    scripts/drc_coverage.py > spec/drc-coverage.json   # after scripts/pdk_drc.py on every macro
    scripts/drc_coverage.py --check                    # what CI runs

For each process this derives, from the reports scripts/pdk_drc.py left beside
the committed GDS and from the installed deck (the same *_ROOT variables), the
SHA-256 of every deck file, how many rules each report lists, the rules the
deck's source names that no report lists, and the layers in the macros that the
source gives no rule or only enumerates.

A report lists a rule once the deck has run it to its output, findings or not.
A rule missing from every report was either switched off or sits behind a
condition the layout did not meet; the specification says which. A name the
source builds from a variable, one rule per metal for example, counts as listed
when any report has a name of that form.

The layer fields are a heuristic: they come from a scan of the deck's source,
which looks for uses of each layer's variable and does not follow the code. A
deck can also look its variables up by name while it runs, as the IHP seal-ring
rule does with every layer in layers_def.drc. A layer only such a lookup can
reach is listed as enumerated, not as without rules.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from check_drc_records import ci_pins
from klayout import db
from pdk_drc import REPO_ROOT, RUNSETS, Runset, deck_runs, read_report, runset_for

RECORD = Path("spec/drc-coverage.json")
OUTPUT = re.compile(r"""\.output\(\s*(['"])(.*?)\1""", re.S)
NUMBERS = re.compile(r"(?:(\w+)\s*=\s*\w+|:(\w+)\s*,\s*|\()\(?\s*(\d+)\s*,\s*(\d+)\s*\)")
WILDCARD = re.compile(r'(\w+)\s*=\s*(?:source\.polygons\(\s*)?"(\d+)/(\d+)"')
ENUMERATION = re.compile(r"\blocal_variable_get\b")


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


def missing_rules(text: str, evaluated: set[str]) -> list[str]:
    def ran(name):
        form = re.compile(".+".join(map(re.escape, re.split(r"#\{.*?\}", name))))
        return any(form.fullmatch(rule) for rule in evaluated)

    return sorted({name for _, name in OUTPUT.findall(text) if not ran(name)})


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


def rules_by_deck(runset: Runset, macros: list[Path], pdk_root: Path) -> dict[str, set[str]]:
    """The rules each deck's reports list, which must be the same for every macro."""
    listed = {}
    for gds in macros:
        for deck, report, _ in deck_runs(runset, pdk_root, gds.with_suffix(".drc.lyrdb")):
            rules = set(read_report(report)[1])
            if differ := listed.setdefault(deck.name, rules) ^ rules:
                raise ValueError(f"{report}: {sorted(differ)} not listed for every macro")
    return listed


def coverage(runset: Runset, macros: list[Path], pdk_root: Path) -> dict:
    sources = deck_sources(runset, pdk_root)
    text = "\n".join(map(code, sources))
    listed = rules_by_deck(runset, macros, pdk_root)
    layers = set().union(*map(stream_layers, macros))
    unnamed = layers - used_layers(text)
    return {
        **ci_pins(REPO_ROOT, runset), **runset.deck_fields(),
        "macros": [gds.stem for gds in macros],
        "deck_sha256": {p.relative_to(pdk_root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        "rules_evaluated": {deck: len(rules) for deck, rules in listed.items()},
        "rules_not_in_any_report": missing_rules(text, set().union(*listed.values())),
        "layers_in_stream": [f"{n}/{d}" for n, d in sorted(layers)],
        "layers_in_stream_without_rules": [f"{n}/{d}" for n, d in sorted(unnamed - enumerated_layers(text))],
        "layers_in_stream_only_enumerated": [f"{n}/{d}" for n, d in sorted(unnamed & enumerated_layers(text))],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Derive the coverage of the PDK DRC runs.")
    parser.add_argument("--check", action="store_true", help=f"compare with {RECORD} instead of printing")
    args = parser.parse_args()
    macros = sorted(REPO_ROOT.glob("art/*/build/*.gds"))
    found = {}
    for name, runset in sorted(RUNSETS.items()):
        root = Path(os.environ[runset.pdk_env + "_ROOT"]).expanduser().resolve()
        found[name] = coverage(runset, [gds for gds in macros if runset_for(gds) == runset], root)
    if not args.check:
        print(json.dumps(found, indent=2))
        return 0
    committed = json.loads((REPO_ROOT / RECORD).read_text(encoding="utf-8"))
    wrong = [f"{name}: {field} differs (committed {committed.get(name, {}).get(field)!r}, live {value!r})"
             for name, fields in found.items() for field, value in json.loads(json.dumps(fields)).items()
             if committed.get(name, {}).get(field) != value]
    print("\n".join(wrong) or f"{RECORD} matches the deck runs", file=sys.stderr if wrong else sys.stdout)
    return int(bool(wrong))


if __name__ == "__main__":
    sys.exit(main())
