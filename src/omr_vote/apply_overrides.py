#!/usr/bin/env python3
"""Copy the voted voices (merge.py output) and apply documented overrides.

Usage: apply_overrides.py MERGED_DIR OVERRIDES.txt OUT_DIR [BAR] [--voices=ID,ID,...]

The voices are MERGED_DIR/<voice>.json: every one-letter name (S, A, T, B), or the
ones --voices names.  BAR is the bar length in quarters, needed only for `cut`.

Override lines:
  V BAR ONSET OLD NEW        change one pitch (e.g. A 194 3/4 A4 A#4)
  V BAR cut FIRST            keep only the first note of the bar, fill the
                             bar with a rest (BAR = bar length, e.g. 3)
  V 0 shift N                transpose the whole voice by N semitones (octave fix)
  V BAR del                  delete the bar (later bars move one left)
  V BAR ins                  insert an empty bar before BAR (drops the last bar,
                             which must be empty: shifts the voice by a bar)
  V BAR add                  insert an empty bar before BAR (the voice grows)
  V BAR set N/D N/D ...      replace the whole bar: pitch name (or r) and
                             duration in quarters, "~" = tie, e.g.
                             S 12 set E5/1 D5/1/2 C#5/1/2 B4/2~
                             (fermatas of the voted bar are kept by onset)
  V BAR fermata ONSET on|off set or remove the fermata of the note at ONSET
Comments start with " #".
"""
import json
import os
import re
import statistics
import sys

import music21 as m

# the pipeline runs python -I: the script's directory is not on sys.path
from .norm import CENTER  # noqa: E402


def parse_rules(ovr):
    """Override file -> list of (voice, bar, op, old, new, reason)."""
    rules = []
    for line in open(ovr, encoding="utf-8"):
        if line.lstrip().startswith("#"):
            continue
        # comments start with " #" (a bare "#" is a sharp, e.g. A#4)
        line_ = line.split(" #", 1)[0].strip()
        if not line_:
            continue
        parts = line_.split()
        why = line.split(" #", 1)[1].strip() if " #" in line else ""
        if parts[2] == "shift":
            rules.append((parts[0], 0, "shift", int(parts[3]), None, why))
            continue
        if parts[2] in ("del", "ins", "add"):
            rules.append((parts[0], int(parts[1]), parts[2], None, None, why))
            continue
        if parts[2] == "set":
            rules.append((parts[0], int(parts[1]), "set", parts[3:], None, why))
            continue
        if parts[2] == "fermata":
            rules.append((parts[0], int(parts[1]), "fermata", parts[3], parts[4] == "on", why))
            continue
        if parts[2] == "cut":
            v, bar = parts[0], parts[1]
            on, old, new = "cut", parts[3], ""
        else:
            v, bar, on, old, new = parts
        why = line.split(" #", 1)[1].strip() if " #" in line else ""
        rules.append((v, int(bar), on, old, new, why))
    return rules


def main():
    told = [a for a in sys.argv[1:] if a.startswith("--voices=")]
    sys.argv[1:] = [a for a in sys.argv[1:] if not a.startswith("--voices=")]
    mdir, ovr, out = sys.argv[1:4]
    rules = parse_rules(ovr)
    import glob
    import os
    vs = [os.path.basename(f)[0] for f in sorted(glob.glob(f"{mdir}/?.json"))]
    if told:
        vs = [v for v in told[-1].split("=", 1)[1].split(",") if v]
    os.makedirs(out, exist_ok=True)
    for v in vs:
        d = json.load(open(f"{mdir}/{v}.json"))
        res = {"voice": v, "measures": d["measures"], "overrides": []}
        for rv, bar, on, old, new, why in rules:
            if rv != v:
                continue
            if on == "shift":
                # an octave override made for readings norm.py had shifted
                # with the old bass centre (50): skip it when the voice is
                # already in range (re-run with the fixed norm.py), so the
                # voice is not moved twice
                ps = [e[1] for mm in res["measures"] for e in mm
                      if e[1] is not None]
                if ps and old % 12 == 0 and v in CENTER:
                    med = statistics.median(ps)
                    if abs(med + old - CENTER[v]) > 6 >= abs(med - CENTER[v]):
                        print(f"{v}: override shift {old} skipped: voice "
                              f"median {med} already in range "
                              f"(centre {CENTER[v]})")
                        continue
                for mm in res["measures"]:
                    for e in mm:
                        if e[1] is not None:
                            p = m.pitch.Pitch(e[4]) if e[4] else m.pitch.Pitch(midi=e[1])
                            if old % 12 == 0:   # keep the spelling (D#, not E-)
                                p.octave += old // 12
                            else:
                                p = p.transpose(old)
                            e[1], e[4] = p.midi, p.nameWithOctave
                res["overrides"].append({"shift": old, "reason": why})
                continue
            if on in ("del", "ins", "add"):
                ms = res["measures"]
                if on == "del":
                    del ms[bar - 1]
                    ms.append([])
                elif on == "add":
                    ms.insert(bar - 1, [])
                else:
                    ms.insert(bar - 1, [])
                    if ms[-1]:
                        raise SystemExit(f"override {v} {bar} ins: last bar not empty")
                    ms.pop()
                res["overrides"].append({"bar": bar, on: True, "reason": why})
                continue
            ev = res["measures"][bar - 1]
            if on == "set":
                from fractions import Fraction
                new_ev, t = [], Fraction(0)
                for tok in old:
                    nm, du = tok.split("/", 1)
                    tie = du.endswith("~")
                    du = Fraction(du.rstrip("~"))
                    if nm == "r":
                        new_ev.append([str(t), None, str(du), False, None, False])
                    else:
                        p = m.pitch.Pitch(nm)
                        new_ev.append([str(t), p.midi, str(du), tie, p.nameWithOctave, False])
                    t += du
                # keep fermatas of the voted bar (by onset)
                fer = {e[0] for e in ev if len(e) > 5 and e[5]}
                for e in new_ev:
                    e[5] = e[0] in fer and e[1] is not None
                ev[:] = new_ev
                res["overrides"].append({"bar": bar, "set": " ".join(old), "reason": why})
                continue
            if on == "fermata":
                hit = [e for e in ev if e[0] == old and e[1] is not None]
                if len(hit) != 1:
                    raise SystemExit(f"override {v} {bar} fermata {old}: no note there in {ev}")
                hit[0][5] = new
                res["overrides"].append({"bar": bar, "onset": old, "fermata": new, "reason": why})
                continue
            if on == "cut":
                from fractions import Fraction
                if len(sys.argv) <= 4:
                    raise SystemExit(f"override {v} {bar} cut: the bar length in quarters "
                                     "is needed as the fourth argument (BAR)")
                full = Fraction(sys.argv[4])
                first = next(e for e in ev if e[1] is not None)
                restdur = full - Fraction(first[2])
                ev[:] = [first[:3] + [False] + first[4:],
                         [first[2], None, str(restdur), False, None, False]]
                res["overrides"].append({"bar": bar, "cut": True, "reason": why})
                continue
            hit = [e for e in ev if e[0] == on and e[4] == old]
            if len(hit) != 1:
                raise SystemExit(f"override {v} {bar} {on} {old}: not found in {ev}")
            p = m.pitch.Pitch(new)
            hit[0][1], hit[0][4] = p.midi, p.nameWithOctave
            res["overrides"].append({"bar": bar, "onset": on, "from": old,
                                     "to": new, "reason": why})
        json.dump(res, open(f"{out}/{v}.json", "w"), indent=1)
        print(v, len(res["overrides"]), "overrides")


if __name__ == "__main__":
    main()
