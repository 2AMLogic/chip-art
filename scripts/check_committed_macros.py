#!/usr/bin/env python3
"""Check that the committed macros are exactly what the specs generate (T3).

Every spec (``art/*/*.yaml``) and every swatch (``chip-art swatch`` on each
shipped process, and the corner swatch) are built into a temporary
directory, and the GDS, LEF, Verilog and Liberty files there are compared with
the ones git tracks under ``art/``: the two sets of paths must be equal and
each pair byte-identical. Previews and JSON reports are not compared.

Nothing under the repository is written, so it is safe to run on uncommitted
work. "Committed" means tracked by git, so a new macro counts once it is
staged; contents are read from the working tree. In a clean checkout, as in
CI, both are the commit.
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SUFFIXES = (".gds", ".lef", ".v", ".lib")


def jobs(root: Path, out: Path) -> list[list[str]]:
    """Every generator invocation that rebuilds ``root`` into ``out``, each
    as the command line ``check_committed_macros`` runs."""
    from gf180_chip_art.process import shipped

    built = [["build", str(spec), "-o", str(out / spec.parent.relative_to(root) / "build")]
             for spec in sorted(root.glob("art/*/*.yaml"))]
    built += [["swatch", "-o", str(out / "art/swatch/build"), "--process", name]
              for name in shipped()]
    return built + [["corner-swatch", "-o", str(out / "art/corner_swatch/build")]]


def generate(root: Path, out: Path) -> None:
    """Build every artwork of ``root`` under ``out``, at its path in the repo."""
    # The generator beside this script, whatever copy is installed.
    path = os.pathsep.join(filter(None, [str(REPO_ROOT / "src"), os.environ.get("PYTHONPATH")]))
    for job in jobs(root, out):
        subprocess.run([sys.executable, "-m", "gf180_chip_art.cli", *job], cwd=root,
                       env={**os.environ, "PYTHONPATH": path}, check=True,
                       stdout=subprocess.DEVNULL)


def tracked(root: Path) -> set[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", *(f"art/*{suffix}" for suffix in SUFFIXES)],
        cwd=root, check=True, capture_output=True, text=True).stdout
    return set(filter(None, listed.split("\0")))


def compare(root: Path, out: Path) -> list[str]:
    """One line per file on which the repository and the build in ``out`` disagree."""
    built = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.suffix in SUFFIXES}
    committed = tracked(root)
    problems = [f"not committed (a spec produces it): {rel}" for rel in built - committed]
    problems += [f"orphaned (no spec produces it): {rel}" for rel in committed - built]
    for rel in built & committed:
        if not (root / rel).is_file():
            problems.append(f"missing from the working tree: {rel}")
        elif (root / rel).read_bytes() != (out / rel).read_bytes():
            problems.append(f"differs from the generator's output: {rel}")
    return sorted(problems)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=REPO_ROOT, help="repository to check")
    root = ap.parse_args(argv).root.resolve()
    # Discover processes from the source tree that ``generate`` runs.
    sys.path.insert(0, str(REPO_ROOT / "src"))
    with tempfile.TemporaryDirectory() as tmp:
        generate(root, Path(tmp))
        problems = compare(root, Path(tmp))
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print("::error::committed macros differ from what the specs generate: "
              "rebuild, then commit new files and remove orphans", file=sys.stderr)
        return 1
    print("committed macros match the specs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
