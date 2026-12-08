#!/usr/bin/env python3
"""Compare a further edition (e.g. photos of a modern print) with the voted result and
with every public-domain edition, bar by bar.

Usage: compare.py VOICE MERGED.json OUT.json READING.json [READING.json ...]

READINGs: OMR readings of the edition to compare (all engines); they are
aligned to the voted voice like in merge.py and voted among themselves.
OUT.json: per bar the edition's reading, the voted reading and the
per-edition readings of merge.py, plus the raw engine readings.
"""
import json
import os
import sys

from . import merge  # noqa: E402
from fractions import Fraction  # noqa: E402


def main():
    voice, merged, out = sys.argv[1:4]
    files = sys.argv[4:]
    d = json.load(open(merged))
    template = [merge.key([(Fraction(e[0]), e[1], Fraction(e[2]), e[3], e[4])
                           for e in mm]) for mm in d["measures"]]
    reads, maps = {}, {}
    for f in files:
        n = os.path.basename(f)[:-5]
        reads[n] = [merge.key(mm) for mm in merge.load(f)]
        maps[n], _ = merge.align(reads[n], template)
    res = []
    for b, tk in enumerate(template):
        engines = {n: (merge.fmt(reads[n][maps[n][b]])
                       if maps[n][b] is not None else None) for n in reads}
        # the engines of this edition: prefer a reading with valid length;
        # ties -> first file (homr)
        cands = [reads[n][maps[n][b]] for n in reads if maps[n][b] is not None]
        ok = [k for k in cands if merge.length_ok(k)]
        mine = (ok or cands or [None])[0]
        same_p = mine is not None and merge.pitches(mine) == merge.pitches(tk)
        same_r = mine is not None and merge.rhythm(mine) == merge.rhythm(tk)
        rep = d["report"][b] if "report" in d else {}
        res.append({"bar": b + 1, "voted": merge.fmt(tk),
                    "edition": merge.fmt(mine) if mine is not None else None,
                    "same_pitch": same_p, "same_rhythm": same_r,
                    "engines": engines, "pd_editions": rep.get("editions", {})})
    json.dump(res, open(out, "w"), indent=1)
    diff = [r for r in res if not (r["same_pitch"] and r["same_rhythm"])]
    print(voice, "bars differing:", len(diff), [r["bar"] for r in diff])


if __name__ == "__main__":
    main()
