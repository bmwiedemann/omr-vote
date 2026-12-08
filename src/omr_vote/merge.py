#!/usr/bin/env python3
"""Align OMR readings bar by bar and vote on the correct reading.

Usage: merge.py NBARS VOICE OUT.json [--fuzzy-c=NAME,...] [--bar=3/2]
                [--editions=SRC=ED,...] [--prefer=ED,ED] READING.json ...

--fuzzy-c: readings (file name without .json) whose C naturals may really
be C sharps (systematic homr error with the soprano clef of the BGA)

READING file names must look like  <source>-<engine>-<voice>.json, e.g.
nba-homr-S.json.  Sources are grouped into editions (two scans of the
same engraving count as one edition).  The built-in table is that of the
BWV 248 project:

    bga, bga2 -> BGA      nba, nba2 -> NBA      rosler -> ROS      sibley -> SIB
    (nba2 = a second scan of the NBA volume)

--editions=scanA=ED1,scanB=ED1,other=ED2 adds to it; a source that is in
no table is an edition of its own (its name in capitals).
--prefer=ED,ED: the editions that win a tie, in this order (default
NBA,BGA); the first one is also the template's source when several
readings have NBARS measures.

Algorithm
  1. every reading is a list of measures (events: onset, midi, dur, tie)
  2. a template of NBARS measures is built from the reading that already
     has NBARS measures and the most measures of correct length (3/8)
  3. each reading is aligned to the template with a global dynamic
     programming alignment (match cost = dissimilarity of two measures,
     gap cost for measures that the OMR merged/split/lost)
  4. per bar every edition votes; within an edition the engines vote
     first (each edition has total weight 1); valid measure length gets
     a bonus.  Ties are broken in favour of the --prefer editions.
  5. steps 3-4 are repeated with the consensus as template
Output: consensus + per-bar details (candidates, support, flags).

Optional learned ensemble (task3 E1/E2), all off by default; the flags must
be given after the three positional arguments:

  --rerank=PATH      re-rank each bar's candidates with the learned scorer
                     (module rerank, see plugin() below); the pick replaces the
                     vote winner, its probability is written to report
                     field "rerank"
  --correct=PATH     run the learned bar corrector (module e2, see plugin())
                     on flagged bars; changed bars get "corrected": true.
                     --correct-all extends this to every bar, per-event
                     confidence is gated by --correct-tau (default 0.5).
                     Needs torch (CPU) in the Python environment.
  --checker=DIR      drop bar readings the checker flagged
                     (inkmap check --mdir, DIR/<reading>.flags.json,
                     its "recommended" kinds) from the vote of that bar, as
                     long as another reading of the bar remains; the bar
                     report lists them in "checker_dropped".  The
                     detector's uncertainty ("review" in the flags files)
                     goes to the report as "checker_review": per bar, the
                     reasons for each SUPPORTING reading of the winner;
                     "risk" = calibrated P(winner wrong) (the lowest risk
                     among its checked supporting readings); risk >=
                     REVIEW_RISK, or no checked reading supports the winner
                     ("unverified"), -> "needs_review": true (report only,
                     the vote is unchanged)
  --risk-product     bar risk = product over the supporting editions (see
                     RISK_PRODUCT; full-score instruments)
"""
import importlib
import json
import os
import sys
from difflib import SequenceMatcher
from fractions import Fraction

EDITION = {"bga": "BGA", "bga2": "BGA", "nba": "NBA", "nba2": "NBA",
           "rosler": "ROS", "sibley": "SIB", "prod": "PROD"}
PREFER = ["NBA", "BGA"]   # --prefer=ED,ED: editions that win a tie, in this order


def edition(name):
    """The edition of a reading "<source>-<engine>-<voice>": by EDITION, else the
    source is an edition of its own."""
    src = name.split("-")[0]
    return EDITION.get(src, src.upper())


def plugin(name):
    """The learned steps (--rerank, --correct) are not part of this package: their
    modules (rerank, e2, editions) are looked for in the directory OMR_VOTE_PLUGINS."""
    d = os.environ.get("OMR_VOTE_PLUGINS")
    if d and d not in sys.path:
        sys.path.append(d)
    try:
        return importlib.import_module(name)
    except ImportError:
        sys.exit(f"merge: this option needs the module {name!r}; set OMR_VOTE_PLUGINS "
                 "to the directory that has it")
BAR = Fraction(3, 2)  # bar length in quarter lengths (--bar=3/2 = 3/8)
BARS = {BAR}  # all valid bar lengths (--bar=3,4 for movements with time changes)
GAP = 0.65

# optional learned ensemble (task3 E1/E2), all off by default and lazily
# imported so plain merge runs need neither numpy nor torch:
RK = None            # --rerank=PATH      learned candidate reranker
CK = None            # --correct=PATH     learned bar corrector (E2)
RTAU = None          # --correct-tau=F    per-event confidence gate (default:
                     #                    the tau chosen at calibration)
CORRECT_ALL = False  # --correct-all      correct every bar, not only flagged
CHECKER = None       # --checker=DIR      {reading: flagged measure indices}
CHECKER_REVIEW = {}  #                    {reading: {measure index: reasons}}
CHECKER_RISK = {}    #                    {reading: {measure index: P(wrong)}}
CHECKER_PROP = {}    #                    {reading: {measure index: key}}: the
                     # detector's version of the bar (measured pitches, key
                     # or printed accidentals, read durations); report only
                     # ("detector_proposals").  Tried as a vote (26 Nov,
                     # all movements vs data/): in place of a dropped reading
                     # 1 bar fixed, 11 broken (both BGA scans outvote the
                     # NBA's split vote; accidentals the detector missed);
                     # only where every reading is flagged: 0 fixed, 1 broken
RISK_PRODUCT = False  # --risk-product: bar risk = product over the EDITIONS
                     # supporting the winner of each edition's lowest risk
                     # (NBA and BGA are read independently; bga/bga2 are one
                     # edition).  Full-score instruments (orch_pipeline.sh):
                     # Nr. 1, 322 checked bars, needs_review 214 -> 31 bars
                     # (mostly beam_amb on agreeing 32nd runs), the one wrong
                     # bar stays marked.  Not validated on the voices.
REVIEW_RISK = 0.12   # bar risk at/above which the report says needs_review
                     # (heldout: BGA-only 71/82 wrong bars at 15 % of the
                     # correct ones, NBA-only 28/44 at 5 %, all eds 3/5 at 3 %)


def load_checker(d):
    """{reading name: set of measure indices} from DIR/*.flags.json."""
    out = {}
    for f in os.listdir(d):
        if not f.endswith(".flags.json"):
            continue
        j = json.load(open(os.path.join(d, f)))
        rec = set(j.get("recommended", []))
        out[f[:-len(".flags.json")]] = {
            int(i) for i, ks in j.get("bars", {}).items()
            if rec.intersection(ks)}
        CHECKER_REVIEW[f[:-len(".flags.json")]] = {
            int(i): ks for i, ks in j.get("review", {}).items()}
        CHECKER_RISK[f[:-len(".flags.json")]] = {
            int(i): p for i, p in j.get("risk", {}).items()}
        CHECKER_PROP[f[:-len(".flags.json")]] = {
            int(i): key([(Fraction(e[0]), e[1], Fraction(e[2])) for e in ev])
            for i, ev in j.get("proposal", {}).items() if ev}
    return out


def load(path):
    d = json.load(open(path))
    meas = []
    for mm in d["measures"]:
        meas.append([(Fraction(e[0]), e[1], Fraction(e[2]),
                      bool(e[3]) if len(e) > 3 else False,
                      e[4] if len(e) > 4 else None,
                      bool(e[5]) if len(e) > 5 else False) for e in mm])
    return meas


def key(mm):
    """Canonical, hashable form of a measure (rests merged, ties dropped)."""
    out = []
    for on, p, du, *_rest in mm:
        if p is None and out and out[-1][1] is None:
            out[-1] = (out[-1][0], None, out[-1][2] + du)
        else:
            out.append((on, p, du))
    if all(p is None for _o, p, _d in out):
        return ("R",)
    return tuple(out)


def length_ok(k):
    if k == ("R",):
        return True
    return sum(d for _o, _p, d in k) in BARS and k[0][0] == 0


def dist(a, b):
    if a == b:
        return 0.0
    if a == ("R",) or b == ("R",):
        return 1.0
    pa = [x[1] for x in a if x[1] is not None]
    pb = [x[1] for x in b if x[1] is not None]
    ra = [(x[0], x[1] is None) for x in a]
    rb = [(x[0], x[1] is None) for x in b]
    sp = SequenceMatcher(None, pa, pb, autojunk=False).ratio()
    sr = SequenceMatcher(None, ra, rb, autojunk=False).ratio()
    return 1.0 - (0.7 * sp + 0.3 * sr)


def align(reading, template):
    """Return list idx[bar] = measure index in reading or None."""
    n, m = len(reading), len(template)
    INF = float("inf")
    D = [[INF] * (m + 1) for _ in range(n + 1)]
    B = [[None] * (m + 1) for _ in range(n + 1)]
    D[0][0] = 0.0
    for i in range(n + 1):
        for j in range(m + 1):
            if i == 0 and j == 0:
                continue
            best, arg = INF, None
            if i > 0 and j > 0:
                c = D[i - 1][j - 1] + dist(reading[i - 1], template[j - 1])
                if c < best:
                    best, arg = c, "M"
            if i > 0 and D[i - 1][j] + GAP < best:
                best, arg = D[i - 1][j] + GAP, "I"   # extra measure
            if j > 0 and D[i][j - 1] + GAP < best:
                best, arg = D[i][j - 1] + GAP, "D"   # missing measure
            D[i][j], B[i][j] = best, arg
    idx = [None] * m
    i, j = n, m
    while i > 0 or j > 0:
        a = B[i][j]
        if a == "M":
            idx[j - 1] = i - 1
            i, j = i - 1, j - 1
        elif a == "I":
            i -= 1
        else:
            j -= 1
    return idx, D[n][m]


def c_variants(k):
    """All keys reachable by turning written C naturals into C sharps."""
    if k == ("R",):
        return {k}
    idx = [i for i, e in enumerate(k) if e[1] is not None and e[1] % 12 == 0]
    out = set()
    for mask in range(1 << len(idx)):
        kk = list(k)
        for b, i in enumerate(idx):
            if mask >> b & 1:
                kk[i] = (kk[i][0], kk[i][1] + 1, kk[i][2])
        out.add(tuple(kk))
    return out


def resolve_fuzzy(cands, fuzzy):
    """Readings in `fuzzy` cannot tell C from C# (homr ignores the C# of
    the key signature in soprano clef).  Map their reading onto a matching
    reading of a non-fuzzy reading if there is one."""
    concrete = {}
    for name, k in cands:
        if name not in fuzzy:
            concrete[k] = concrete.get(k, 0) + 1
    out = []
    for name, k in cands:
        if name in fuzzy:
            vs = c_variants(k)
            match = [c for c in concrete if c in vs]
            if match:
                k = max(match, key=lambda c: concrete[c])
        out.append((name, k))
    return out


def pitches(k):
    return () if k == ("R",) else tuple(p for _o, p, _d in k if p is not None)


def rhythm(k):
    return ("R",) if k == ("R",) else tuple((o, d, p is None) for o, p, d in k)


def combine(r, p):
    """Fill rhythm pattern r with pitch sequence p (None if counts differ)."""
    if r == ("R",):
        return ("R",) if not p else None
    if sum(1 for _o, _d, isr in r if not isr) != len(p):
        return None
    it = iter(p)
    return tuple((o, None if isr else next(it), d) for o, d, isr in r)


def tally(items, eds_of, abstain=None):
    """items: list of (edition, reading_name, value) -> score/support.
    abstain: {edition: number of its readings the checker dropped}; they
    keep their share of the edition's vote (so dropping one wrong reading
    does not hand the whole vote to the edition's other reading)."""
    by_ed = {}
    for ed, name, v in items:
        by_ed.setdefault(ed, []).append((name, v))
    score, support = {}, {}
    for ed, lst in by_ed.items():
        n_ed = len(lst) + (abstain or {}).get(ed, 0)
        for name, v in lst:
            score[v] = score.get(v, 0.0) + 1.0 / n_ed
            support.setdefault(v, []).append(name)

    def rank(v):
        eds = {eds_of(n) for n in support[v]}
        return (score[v],) + tuple(e in eds for e in PREFER)
    return sorted(score, key=rank, reverse=True), score, support


def vote(cands, abstain=None):
    """cands: list of (reading_name, key).

    Pitch sequence and rhythm are voted separately: every reading votes on
    the pitches, only readings with a correct bar length vote on the rhythm
    (Audiveris often drops rests).  Within an edition the readings share
    one vote.  The winner is the winning rhythm filled with the winning
    pitches; if they do not fit, the best exact reading wins.
    Returns (winner, info)."""
    ed = edition
    by_ed = {}
    for name, k in cands:
        by_ed.setdefault(ed(name), []).append((name, k))
    pr, ps, psup = tally([(ed(n), n, pitches(k)) for n, k in cands], ed,
                         abstain)
    rr, rs, rsup = tally([(ed(n), n, rhythm(k)) for n, k in cands
                          if length_ok(k)], ed, abstain)
    xr, xs, xsup = tally([(ed(n), n, k) for n, k in cands], ed, abstain)
    win = None
    if rr:
        win = combine(rr[0], pr[0])
    if win is None:
        ok = [k for k in xr if length_ok(k)]
        win = ok[0] if ok else xr[0]
    p2 = ps[pr[1]] if len(pr) > 1 else 0.0
    r2 = rs[rr[1]] if len(rr) > 1 else 0.0
    info = {
        "pscore": ps.get(pitches(win), 0.0), "pscore2": p2,
        "rscore": rs.get(rhythm(win), 0.0), "rscore2": r2,
        "support": [n for n, k in cands if pitches(k) == pitches(win)],
        "exact": {k: (xs[k], xsup[k]) for k in xr},
        "by_ed": by_ed,
    }
    return win, info


def edition_reading(lst):
    """Reading of one edition: the vote restricted to its readings."""
    return vote(lst)[0]


def fmt(k):
    if k == ("R",):
        return "R"
    names = "C C# D D# E F F# G G# A A# B".split()
    out = []
    for on, p, du in k:
        s = "r" if p is None else f"{names[p % 12]}{p // 12 - 1}"
        out.append(f"{s}/{du}")
    return " ".join(out)


FUZZY = set()


def rerank_score(bar_like):
    """RK-based candidate scoring; returns (fmt, probability) or (None, 0)."""
    return plugin("rerank").score_bar(bar_like, RK)


def merge_keys_equal(a, b):
    """vote-candidate key equality (both come from the same key space; the
    winner is always one of the resolved candidates)."""
    return a == b


def main():
    nbars, voice, out = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    files = sys.argv[4:]
    global BAR, BARS, RK, CK, RTAU, CORRECT_ALL, CHECKER, RISK_PRODUCT, PREFER
    while files and files[0].startswith("--"):
        opt = files.pop(0)
        if opt.startswith("--fuzzy-c="):
            FUZZY.update(opt.split("=", 1)[1].split(","))
        elif opt.startswith("--bar="):
            BARS = {Fraction(x) for x in opt.split("=", 1)[1].split(",")}
            BAR = max(BARS)
        elif opt.startswith("--editions="):
            EDITION.update(x.split("=", 1) for x in opt.split("=", 1)[1].split(",") if x)
        elif opt.startswith("--prefer="):
            PREFER = [x for x in opt.split("=", 1)[1].split(",") if x]
        elif opt.startswith("--rerank="):
            RK = plugin("rerank").load_model(opt.split("=", 1)[1])
        elif opt.startswith("--correct="):
            CK = plugin("e2").load_corrector(opt.split("=", 1)[1])
        elif opt.startswith("--correct-tau="):
            RTAU = float(opt.split("=", 1)[1])
        elif opt == "--correct-all":
            CORRECT_ALL = True
        elif opt == "--risk-product":
            RISK_PRODUCT = True
        elif opt.startswith("--checker="):
            d = opt.split("=", 1)[1]
            CHECKER = load_checker(d) if os.path.isdir(d) else None
    readings = {}
    for f in files:
        name = os.path.basename(f)[:-5]
        readings[name] = [key(mm) for mm in load(f)]
        readings[name + "#raw"] = load(f)
    names = [n for n in readings if not n.endswith("#raw")]

    def quality(n):
        r = readings[n]
        return (len(r) == nbars, bool(PREFER) and edition(n) == PREFER[0],
                sum(length_ok(k) for k in r))
    template = list(readings[max(names, key=quality)])
    if len(template) != nbars:
        template = (template + [("R",)] * nbars)[:nbars]

    vote_cands = {}
    for _it in range(3):
        maps, costs = {}, {}
        for n in names:
            maps[n], costs[n] = align(readings[n], template)
        cons, bars = [], []
        for b in range(nbars):
            vote_cands[b] = []
            cands = [(n, readings[n][maps[n][b]]) for n in names
                     if maps[n][b] is not None]
            if not cands:
                cons.append(template[b])
                bars.append({"bar": b + 1, "winner": template[b],
                             "flag": "no-reading"})
                continue
            dropped = []
            if CHECKER:
                dropped = [n for n, _k in cands
                           if maps[n][b] in CHECKER.get(n, ())]
                keep = [c for c in cands if c[0] not in dropped]
                if keep and dropped:
                    cands = keep
                else:
                    dropped = []
            cands = resolve_fuzzy(cands, FUZZY)
            abstain = {}
            for n in dropped:
                e_ = edition(n)
                abstain[e_] = abstain.get(e_, 0) + 1
            win, info = vote(cands, abstain)
            vote_cands[b] = cands
            ed_read = {ed: edition_reading(lst)
                       for ed, lst in info["by_ed"].items()}
            rerank_p = None
            if RK is not None:
                _ed = plugin("editions")
                q = BAR / 4                       # nominal bar in quarters
                bar_like = {
                    "voice": voice, "time": f"{q.numerator}/{q.denominator}",
                    "barlens": [str(x) for x in sorted(BARS)],
                    "flag": None,
                    "pscore": info["pscore"], "rscore": info["rscore"],
                    "pscore2": info["pscore2"], "rscore2": info["rscore2"],
                    "candidates": [{"reading": fmt(k), "score": sc,
                                    "support": sup}
                                   for k, (sc, sup) in info["exact"].items()],
                    "ev": {n: _ed.ev_str([(e[0], e[1], e[2], e[3])
                                          for e in readings[n + "#raw"]
                                          [maps[n][b]]])
                           for n, _k in cands},
                    "ed_ev": {ed: _ed.ev_str([(o, p, d, False)
                                              for o, p, d in k])
                              if k != ("R",) else ""
                              for ed, k in ed_read.items()},
                    "winner_ev": _ed.ev_str([(o, p, d, False)
                                             for o, p, d in win])
                    if win != ("R",) else "",
                }
                pick_fmt, rerank_p = rerank_score(bar_like)
                rerank_applied = False
                if pick_fmt is not None:
                    for _n, k in cands:
                        if fmt(k) == pick_fmt:
                            win = k
                            rerank_applied = True
                            break
            flag = None
            if min(info["pscore"], info["rscore"]) < 1.5:
                flag = "weak"
            if (info["pscore2"] >= 0.75 * info["pscore"]
                    or info["rscore2"] >= 0.75 * info["rscore"]):
                flag = "close"
            if not length_ok(win):
                flag = "bad-length"
            cons.append(win)
            bars.append({"bar": b + 1, "winner": win, "flag": flag,
                         "info": info, "editions": ed_read,
                         "rerank": rerank_p, "rerank_applied": rerank_applied
                         if RK is not None else None,
                         "checker_dropped": dropped})
        template = cons

    # ties: majority of the supporting raw readings, note by note.  If the
    # reranker overrode the vote winner, recompute the support of the NEW
    # winner (the vote's support belongs to the old one).
    result = []
    for b, info in enumerate(bars):
        win = info["winner"]
        sup = info["info"]["support"] if "info" in info else []
        if RK is not None and sup:
            sup = [n for n, k in vote_cands[b]
                   if merge_keys_equal(k, win)] or sup
        ev = []
        if win != ("R",):
            for (on, p, du) in win:
                ties, spell, ferm = [], {}, 0
                for n in sup:
                    raw = readings[n + "#raw"][maps[n][b]]
                    for e in raw:
                        if e[0] == on and e[1] == p:
                            ties.append((n, e[3]))
                            ferm += e[5]
                            if e[4]:
                                spell[e[4]] = spell.get(e[4], 0) + 1
                # each edition has one vote (its readings share it)
                tie = False
                if p is not None and ties:
                    per_ed = {}
                    for n_, t_ in ties:
                        per_ed.setdefault(edition(n_), []).append(t_)
                    score_t = sum(sum(x) / len(x) for x in per_ed.values())
                    tie = score_t * 2 > len(per_ed)
                    if score_t * 2 == len(per_ed) and PREFER and PREFER[0] in per_ed:
                        tie = sum(per_ed[PREFER[0]]) * 2 > len(per_ed[PREFER[0]])
                name = max(spell, key=spell.get) if spell else None
                # fermata if any supporting reading saw one (OMR misses
                # many; build.py spreads them over all voices)
                ev.append([str(on), p, str(du), bool(tie), name, ferm > 0])
        result.append(ev)

    rep = []
    for info in bars:
        r = {"bar": info["bar"], "winner": fmt(info["winner"]),
             "flag": info["flag"]}
        if info.get("rerank") is not None:
            r["rerank"] = round(info["rerank"], 3)
            if not info.get("rerank_applied"):
                r["rerank"] = None     # pick was not an applicable candidate
        if info.get("checker_dropped"):
            r["checker_dropped"] = info["checker_dropped"]
        if CHECKER is not None and "info" in info:
            b = info["bar"] - 1
            sup = [n for n in info["info"].get("support", [])
                   if n in CHECKER and n in maps and b < len(maps[n])]
            rv = {n: CHECKER_REVIEW.get(n, {}).get(maps[n][b])
                  for n in sup}
            rv = {n: v for n, v in rv.items() if v}
            if rv:
                r["checker_review"] = rv
            # the detector's versions of this bar (report only)
            pp = {n: fmt(CHECKER_PROP[n][maps[n][b]]) for n in maps
                  if n in CHECKER_PROP and b < len(maps[n])
                  and maps[n][b] in CHECKER_PROP[n]}
            if pp:
                r["detector_proposals"] = pp
            # bar risk: the winner is wrong only if ALL its supporting
            # readings are wrong the same way, so at most the lowest risk
            # among its CHECKED supporting readings (conservative); other
            # engines' readings carry no detector check.  Checked readings
            # exist for the bar but none supports the winner -> unverified
            rk = [CHECKER_RISK.get(n, {}).get(maps[n][b]) for n in sup]
            rk = [x for x in rk if x is not None]
            if rk and RISK_PRODUCT:
                per = {}
                for n in sup:
                    x = CHECKER_RISK.get(n, {}).get(maps[n][b])
                    if x is not None:
                        e_ = edition(n)
                        per[e_] = min(per.get(e_, 1.0), x)
                p_ = 1.0
                for x in per.values():
                    p_ *= x
                rk = [round(p_, 4)]
            if rk:
                r["risk"] = min(rk)
                if r["risk"] >= REVIEW_RISK:
                    r["needs_review"] = True
            elif any(n in CHECKER and maps[n][b] is not None
                     for n in maps):
                r["unverified"] = True
                r["needs_review"] = True
        if "info" in info:
            i = info["info"]
            r["pitch_score"] = round(i["pscore"], 2)
            r["rhythm_score"] = round(i["rscore"], 2)
            r["candidates"] = [
                {"reading": fmt(k), "score": round(sc, 2), "support": sup}
                for k, (sc, sup) in i["exact"].items()]
            r["editions"] = {ed: (fmt(k) if k is not None else None)
                             for ed, k in info["editions"].items()}
        rep.append(r)
    if CK is not None:
        _e2 = plugin("e2")
        mdl, von, vp, vd, temps, platt, ck_tau = CK
        rtau = RTAU if RTAU is not None else (ck_tau or 0.0)
        n_fix = n_reject = 0
        for i, info in enumerate(bars):
            if not (CORRECT_ALL or info.get("flag")):
                continue
            ev = [(Fraction(e[0]), e[1], Fraction(e[2]),
                   bool(e[3]) if len(e) > 3 else False) for e in result[i]]
            new = _e2.correct_events(ev, mdl, von, vp, vd, temps, tau=rtau,
                                     platt=platt)
            if not new or [tuple(x[:3]) for x in new] == \
                    [tuple(x[:3]) for x in ev]:
                continue
            # accept/reject: never break a bar that passes the metre check;
            # fixes of broken metres and content fixes of valid bars pass
            newk = key([(o, p, d) for o, p, d, _t in new])
            oldk = key([(o, p, d) for o, p, d, _t in ev])
            if length_ok(oldk) and not length_ok(newk):
                n_reject += 1
                continue
            spell = {}
            for r in result[i]:
                spell.setdefault((Fraction(r[0]), r[1]),
                                 (r[4] if len(r) > 4 else None,
                                  bool(r[5]) if len(r) > 5 else False))
            result[i] = [[str(on), p, str(du), bool(t),
                          *spell.get((on, p), (None, False))]
                         for on, p, du, t in new]
            rep[i]["winner"] = fmt(key([(o, p, d) for o, p, d, _t in new]))
            rep[i]["corrected"] = True
            n_fix += 1
        if n_fix or n_reject:
            print(f"corrector: {n_fix} bars changed, {n_reject} rejected "
                  f"(length check; tau {rtau})")
    json.dump({"voice": voice, "measures": result, "report": rep,
               "align_cost": costs,
               "maps": maps}, open(out, "w"), indent=1)
    flags = [r for r in rep if r["flag"]]
    print(f"{voice}: {nbars} bars, flagged {len(flags)}:",
          " ".join(f"{r['bar']}{r['flag'][0]}" for r in flags))
    if CHECKER is not None:
        nr = [r for r in rep if r.get("needs_review")]
        rk = [r["risk"] for r in rep if "risk" in r]
        print(f"{voice}: needs_review {len(nr)} bars (risk >= {REVIEW_RISK}"
              f" or unverified), expected wrong <= {sum(rk):.1f}:",
              " ".join(f"{r['bar']}" + ("u" if r.get("unverified") else "")
                       for r in nr))


if __name__ == "__main__":
    main()
