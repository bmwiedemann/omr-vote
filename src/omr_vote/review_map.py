#!/usr/bin/env python3
"""Map the vote's review report onto the bar numbers of data/.

Usage: review_map.py MERGED_DIR OVERRIDES.txt [--voices=ID,ID,...]

("data/" below is where the project these tools come from keeps the corrected
voices, i.e. the output of apply_overrides.py; continuo.json is an optional staff
reading in piano_apply.py's format next to OVERRIDES.txt.  The voices are every
one-letter MERGED_DIR/<voice>.json, or the ones --voices names.)

merge.py writes risk / needs_review per bar of the OMR reading
(MERGED_DIR/V.json, "report").  The overrides that build data/NN/voices
also delete and insert whole bars (V BAR del / ins / add), so after such a
line every later bar of data/ is a different bar of the report: the review
list pointed one bar off (Nr. 21 B, 26 T, 27 B) and the bars that needed a
look were not the ones marked.  This applies the same bar operations to
the report and writes MERGED_DIR/V.review.json:

  {"voice": V, "bars": [{"bar": data bar, "omr_bar": report bar or null,
    "winner", "risk", "needs_review", "unverified", "override": [ops]}],
   "needs_review": [data bars]}

Bars whose content an override decides (set, cut, a pitch change) and bars
inserted by ins/add were decided by hand: they keep their risk but are not
needs_review.  data/ itself is not touched.

Bar shifts nobody has found yet (an engine adds or loses a whole bar and
the vote follows): a voice that is one bar off sounds against the other
voices -- and the continuo, data/NN/continuo.json, when it exists -- far
better at offset +-1 than at 0.  Over windows of SHIFT_WIN bars: share of
consonant intervals (3rds, 6ths, 5ths, unisons/octaves; 4ths half) at the
voice's onsets, and for the bass the share of onsets doubling the continuo
(same pitch class).  >= SHIFT_RUN consecutive windows where an offset of
+-1 is clearly better mark their bars "shift_suspect": offset and
needs_review.  Found 21 B (bars 4-62) and 26 T (1-27) with their overrides
removed; with them, no movement fires.  Single-voice movements without a
continuo file are not covered.
"""
import glob
import json
import os
import re
import sys
from fractions import Fraction

from .apply_overrides import parse_rules  # noqa: E402


def map_report(rep, rules, v):
    """Report entries of voice v -> per-bar entries in data/ numbering."""
    bars = [{"omr_bar": r["bar"], "winner": r.get("winner"),
             "risk": r.get("risk"),
             "needs_review": bool(r.get("needs_review")),
             "unverified": bool(r.get("unverified")), "override": []}
            for r in rep]
    blank = lambda op: {"omr_bar": None, "winner": None, "risk": None,
                        "needs_review": False, "unverified": False,
                        "override": [op]}
    # same order as apply_overrides.main: rules in file order
    for rv, bar, on, _old, _new, _why in rules:
        if rv != v or on == "shift":
            continue
        if on == "del":
            del bars[bar - 1]
            bars.append(blank("filler"))
        elif on in ("ins", "add"):
            bars.insert(bar - 1, blank(on))
            if on == "ins":
                bars.pop()
        elif 1 <= bar <= len(bars):
            bars[bar - 1]["override"].append(on if on in ("set", "cut")
                                             else "pitch")
            bars[bar - 1]["needs_review"] = False
    for i, b in enumerate(bars):
        b["bar"] = i + 1
    return bars


SHIFT_WIN = 4         # bars per window
SHIFT_RUN = 3         # consecutive windows needed
CONS = {0: 1.0, 3: 1.0, 4: 1.0, 7: 1.0, 8: 1.0, 9: 1.0, 5: 0.5}
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def map_measures(ms, rules, v):
    """The voted measures of voice v with the del/ins/add bar operations."""
    ms = [list(m) for m in ms]
    for rv, bar, on, *_ in rules:
        if rv != v:
            continue
        if on == "del":
            del ms[bar - 1]
            ms.append([])
        elif on in ("ins", "add"):
            ms.insert(bar - 1, [])
            if on == "ins":
                ms.pop()
    return ms


def _midi(name):
    m = re.fullmatch(r"([A-G])([#-]*)(-?\d+)", name)
    return 12 * (int(m[3]) + 1) + _PC[m[1]] + m[2].count("#") \
        - m[2].count("-")


def continuo_staves(path):
    """data/NN/continuo.json -> list of staves, each a list of measures of
    [onset, lowest midi, dur] (first layer)."""
    if not os.path.exists(path):
        return []
    ms = json.load(open(path))["measures"]
    staffs = sorted({st for mm in ms for st in (mm or {})})
    out = []
    for st in staffs:
        out.append([[[e[0], min(_midi(x) for x in e[1]), e[2]]
                     for lay in (mm or {}).get(st, [])[:1] for e in lay
                     if e[1]] for mm in ms])
    return out


def _notes(m):
    return [(Fraction(e[0]), Fraction(e[2]), e[1]) for e in m
            if e[1] is not None]


def _sounding(m, t):
    for on, du, p in _notes(m):
        if on <= t < on + du:
            return p
    return None


def _score(a, refs, fn):
    c = n = 0.0
    for on, _du, p in _notes(a):
        for o in refs:
            q = _sounding(o, on)
            if q is not None:
                c += fn((p - q) % 12)
                n += 1
    return c, n


def shift_suspects(voices, cont):
    """{voice: {bar (1-based): offset}} for bars in a run of windows where
    the voice fits the others clearly better one bar off."""
    res = {}
    for v, ms in voices.items():
        refs = [voices[u] for u in voices if u != v] + cont
        if not refs:
            continue
        nb = len(ms)
        tests = [(refs, lambda i: CONS.get(i, 0.0), 0.25, 0.65, None)]
        if v == "B" and cont:      # the bass mostly doubles the continuo
            tests.append((cont, lambda i: float(i == 0), 0.35, None, 0.5))
        per = {}                    # window start -> offset
        for rf, fn, gain, lo_max, hi_min in tests:
            S = {o: [_score(ms[k], [x[k + o] for x in rf
                                    if 0 <= k + o < len(x)], fn)
                     for k in range(nb)] for o in (-1, 0, 1)}
            for k in range(nb - SHIFT_WIN + 1):
                r = {}
                for o in (-1, 0, 1):
                    c = sum(S[o][j][0] for j in range(k, k + SHIFT_WIN))
                    n = sum(S[o][j][1] for j in range(k, k + SHIFT_WIN))
                    r[o] = c / n if n >= 8 else None
                if r[0] is None or (lo_max is not None and r[0] >= lo_max):
                    continue
                for o in (-1, 1):
                    if r[o] is not None and r[o] - r[0] >= gain and \
                            (hi_min is None or r[o] >= hi_min):
                        per.setdefault(k, o)
        marks, run = {}, []
        for k in sorted(per) + [None]:
            if run and (k is None or k != run[-1] + 1):
                if len(run) >= SHIFT_RUN:
                    for j in range(run[0], run[-1] + SHIFT_WIN):
                        marks[j + 1] = per[run[0]]
                run = []
            if k is not None:
                run.append(k)
        if marks:
            res[v] = marks
    return res


def main():
    told = [a for a in sys.argv[1:] if a.startswith("--voices=")]
    sys.argv[1:] = [a for a in sys.argv[1:] if not a.startswith("--voices=")]
    mdir, ovr = sys.argv[1:3]
    told = [f"{mdir}/{v}.json" for v in told[-1].split("=", 1)[1].split(",") if v] \
        if told else []
    rules = parse_rules(ovr) if os.path.exists(ovr) else []
    data = {}
    for f in told or sorted(glob.glob(f"{mdir}/?.json")):
        data[os.path.basename(f)[:-5]] = json.load(open(f))
    cont = continuo_staves(os.path.join(os.path.dirname(ovr),
                                        "continuo.json"))
    sus = shift_suspects({v: map_measures(d["measures"], rules, v)
                          for v, d in data.items()}, cont)
    for v, d in data.items():
        rep = d.get("report")
        if not rep:
            continue
        bars = map_report(rep, rules, v)
        for i, b in enumerate(bars):
            o = sus.get(v, {}).get(i + 1)
            if o is not None:
                b["shift_suspect"] = o
                b["needs_review"] = True
        nr = [b["bar"] for b in bars if b["needs_review"]]
        moved = sum(1 for b in bars
                    if b["omr_bar"] is not None and b["omr_bar"] != b["bar"])
        json.dump({"voice": v,
                   "bars": [{k: b[k] for k in ("bar", "omr_bar", "winner",
                                                "risk", "needs_review",
                                                "unverified", "override",
                                                "shift_suspect") if k in b}
                            for b in bars],
                   "needs_review": nr},
                  open(f"{mdir}/{v}.review.json", "w"), indent=1)
        sh = sorted(sus.get(v, {}))
        print(f"{v}: needs_review {len(nr)} bars (data/ numbering"
              + (f", {moved} bars renumbered by del/ins/add" if moved else "")
              + "):", " ".join(map(str, nr)))
        if sh:
            print(f"{v}: possibly shifted by a bar (offset "
                  f"{sus[v][sh[0]]:+d}): bars {sh[0]}-{sh[-1]}")


if __name__ == "__main__":
    main()
