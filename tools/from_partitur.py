#!/usr/bin/env python3
"""Mechanical import of the omr-vote modules from the scripts of the BWV 248 project.

Usage: from_partitur.py PARTITUR_CHECKOUT COMMIT OUT_DIR

Takes the files of FILES from `git show COMMIT:<scripts>/<name>.py` (the commit, not the
working tree) and turns their flat sibling imports (`import merge`, `from norm import
CENTER`, after a `sys.path.insert` of the script directory) into package imports.
OUT_DIR gets src/omr_vote/<name>.py.  Everything else in this repository was done by
hand on top of this output.

To carry a later fix over: run this for the base commit (file ORIGIN) and for the new
commit into two scratch directories and apply the diff between them here.

Deterministic: the same commit gives the same bytes.
"""
import os
import re
import subprocess
import sys

SCRIPTS = "BWV248/gemeinfrei/scripts"
FILES = ["norm", "merge", "merge_mvt", "apply_overrides", "piano_apply", "review_map",
         "compare"]
PKG = "omr_vote"
MODS = "|".join(FILES)
IMPORT_RE = re.compile(r"^import (" + MODS + r")( as \w+)?(\s*#.*)?$")
FROM_RE = re.compile(r"^from (" + MODS + r") import ")
PATH_RE = re.compile(r"^sys\.path\.insert\(0, (HERE|os\.path\.dirname\(os\.path\.abspath\("
                     r"__file__\)\))\)\s*$")


def rewrite(text):
    out = []
    for line in text.split("\n"):
        if PATH_RE.match(line):          # top level only: the package needs no path entry
            continue
        m = IMPORT_RE.match(line)
        if m:
            line = f"from . import {m.group(1)}{m.group(2) or ''}{m.group(3) or ''}"
        else:
            m = FROM_RE.match(line)
            if m:
                line = f"from .{m.group(1)} import " + line[m.end():]
        out.append(line)
    return "\n".join(out)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__.split("\n\n")[1])
    partitur, commit, outdir = sys.argv[1:]
    os.makedirs(os.path.join(outdir, "src", PKG), exist_ok=True)
    for name in FILES:
        text = subprocess.run(
            ["git", "-C", partitur, "show", f"{commit}:{SCRIPTS}/{name}.py"],
            check=True, capture_output=True).stdout.decode("utf-8")
        with open(os.path.join(outdir, "src", PKG, name + ".py"), "w", encoding="utf-8",
                  newline="\n") as f:
            f.write(rewrite(text))
    print(len(FILES), "modules from", commit)


if __name__ == "__main__":
    main()
