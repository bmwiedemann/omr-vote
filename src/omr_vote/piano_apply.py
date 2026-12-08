#!/usr/bin/env python3
"""Apply hand corrections to the piano reading.

Usage: piano_apply.py RAW.json OVERRIDES.txt OUT.json
  also for the full score (data/NN/orch/raw.json, orch_overrides.txt): staff =
  instrument id (orchestra.json) instead of RH/LH

OVERRIDES.txt, one rule per line ('#' at the line start or after a blank starts a comment):
  RH 3 set D5/1 C#5/1 E5/2 | F#4+A4/2 G4/2     replace bar 3 of the right hand;
                                               voices separated by '|', chord
                                               pitches joined by '+', 'r' = rest,
                                               '~' after the duration = tie,
                                               's' = invisible rest (a gap)
  LH 4 set r/4                                 a whole-bar rest
  RH 0 shift 12                                transpose the whole staff (octave)
  LH 22 clef 3:treble 9/2:bass                 clef changes in bar 22 (onset in quarters);
                                               'LH 25 clef -' removes them
  Bc 10 tie                                    tie the last note of bar 10 (voice 1) over
                                               the barline (a tie the reading lost at a
                                               system break)
  ALL 5 insert                                 insert an empty bar before bar 5
  ALL 5 delete                                 delete bar 5 (an extra bar of the reading)
  Bar numbers refer to the state after the preceding lines.
Durations in quarters (1/2 = eighth).
"""
import json
import re
import sys
from fractions import Fraction


def parse_voice(text):
    ev, t = [], Fraction(0)
    for tok in text.split():
        p, d = tok.split("/", 1)
        tie = d.endswith("~")
        d = Fraction(d.rstrip("~"))
        if p == "s":
            t += d
            continue
        ev.append([str(t), [] if p == "r" else p.split("+"), str(d), tie])
        t += d
    return ev


def shift(p, n):
    import music21 as m
    q = m.pitch.Pitch(p)
    if n % 12 == 0:
        q.octave += n // 12
    else:
        q = q.transpose(n)
    return q.nameWithOctave


def apply(d, ovr):
    """Apply the rules of OVERRIDES file ovr to d["measures"] in place; returns their number."""
    ms = d["measures"]
    n = 0
    for line in open(ovr) if ovr != "-" else []:
        line = re.sub(r"(^|\s)#.*$", "", line).strip()   # '#' in F#4 is no comment
        if not line:
            continue
        staff, bar, op, *rest = line.split(None, 3)
        bar = int(bar)
        if op == "insert":
            # an empty bar with the staves of its neighbour (RH/LH or instruments)
            nb = ms[min(bar - 1, len(ms) - 1)] if ms else {"RH": [], "LH": []}
            ms.insert(bar - 1, {k: [] for k in nb if k != "clefs"})
        elif op == "delete":
            del ms[bar - 1]
        elif op == "clef":
            cl = ms[bar - 1].setdefault("clefs", {})
            cl.pop(staff, None)
            if rest and rest[0].strip() != "-":
                cl[staff] = [[t.split(":")[0], t.split(":")[1]] for t in rest[0].split()]
            if not cl:
                del ms[bar - 1]["clefs"]
        elif op == "shift":
            k = int(rest[0])
            for mm in ms:
                for v in mm.get(staff, []):
                    for e in v:
                        e[1] = [shift(p, k) for p in e[1]]
        elif op == "tie":
            # tie the last note of the bar (voice 1) to the next bar's first note
            ev = [e for e in ms[bar - 1][staff][0] if e[1]]
            if not ev:
                raise SystemExit(f"tie: no note in {staff} bar {bar}")
            ev[-1][3] = True
        elif op == "set":
            ms[bar - 1][staff] = [parse_voice(v) for v in rest[0].split("|")]
        else:
            raise SystemExit(f"unknown override: {line}")
        n += 1
    return n


def main():
    raw, ovr, out = sys.argv[1:4]
    d = json.load(open(raw))
    n = apply(d, ovr)
    json.dump(d, open(out, "w"), indent=0)
    print(out, n, "overrides")


if __name__ == "__main__":
    main()
