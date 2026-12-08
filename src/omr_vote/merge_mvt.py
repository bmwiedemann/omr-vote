#!/usr/bin/env python3
"""Vote every voice of one movement (one directory of readings).

Usage: merge_mvt.py MDIR [--time=3/4] [--nbars=N] [--time-changes=4/4,3/2]
                    [--parts=S,A,T,B] [--cross-check] [--voices=ID,ID,...]
                    [--movements=FILE [--nr=N]]
                    [--primary=nba] [--cross=bga] [--main-engine=homr]
                    [--weak=aud,gamera] [--fuzzy-c=NAME,...]
                    [--editions=SRC=ED,...] [--prefer=ED,ED]

Readings: MDIR/norm/<source>-<engine>-<voice>.json (norm.py), e.g.
norm/nba-homr-S.json, norm/nba-aud-S.json, norm/bga-homr-S.json.  Writes
MDIR/merged/<voice>.json (merge.py) and MDIR/merged/review.json (bars where the
readings differ).  MDIR/check/<reading>.flags.json (the checker's flags), when
there, go into the vote (merge.py --checker).

What the movement is:
  --time           the metre; --time-changes: further metres inside the movement
  --nbars          number of bars; without it the most frequent bar count of the
                   primary source's main-engine readings (guess_nbars)
  --parts          the voices to vote (default S,A,T,B)
  --movements=FILE a JSON table {NR: {"time", "nbars", "time_changes": {bar: metre},
                   "voices", "orch_nbars"}} instead of the options above; NR is
                   --nr or the name of MDIR

Which reading has which role (defaults: the BWV 248 project):
  --primary        the source the result should follow (nba)
  --cross          a second, independent edition used as a cross-check (bga)
  --main-engine    the engine whose readings always vote (homr)
  --weak           engines whose reading of a voice is dropped when it agrees with
                   the first result in < 80 % of the bars with notes (aud,gamera)
  --fuzzy-c        readings whose C naturals may be C sharps (merge.py); bars that
                   differ only by that are not listed in review.json
                   (default: the BGA soprano and tenor readings of homr)
  --editions, --prefer   as merge.py (default prefer: the editions of --primary
                   and --cross)

--cross-check (full scores; --voices=LIST is short for --parts=LIST --cross-check):
the bar risk is the product over the editions, and needs_review is also set where the
primary source is outvoted, the cross edition's readings agree against the winner, the
result has a wrong bar length, the primary reading has two voices or chords, or the
main engine and a sign reading (MDIR/sign/<primary>-reader-<voice>.json, not in the
vote) differ in pitches.  The report fields carry the source names:
"<primary>_outvoted", "<cross>_conflict", "<primary>_layers", "<cross>_layers",
"bad_length", "homr_reader".
"""
import collections
import glob
import json
import os
import subprocess
import sys
from fractions import Fraction

from . import command, merge  # noqa: E402


BARLENS = set()   # bar lengths of the movement (for merge.length_ok)
EXTRA = []   # options handed on to merge.py (--risk-product, --editions, --prefer)
PRIMARY = "nba"            # --primary: the source the result should follow
CROSS = "bga"              # --cross: the edition used as a cross-check
MAIN = "homr"              # --main-engine: its readings always vote
WEAK = ("aud", "gamera")   # --weak: engines behind the 80 % quality gate
FUZZY_C = "bga-homr-S,bga-homr-T,bga2-homr-S,bga2-homr-T"   # --fuzzy-c


def is_primary(name):
    return merge.edition(name) == merge.edition(PRIMARY)


def is_cross(name):
    return merge.edition(name) == merge.edition(CROSS)


def guess_nbars(mdir):
    """The most frequent bar count of the primary source's main-engine readings.  When
    two counts are equally frequent there, the one more readings of all sources have,
    then the smaller one (never the order of the directory listing)."""
    every = collections.Counter(len(json.load(open(f))["measures"])
                                for f in glob.glob(f"{mdir}/norm/*.json"))
    first = collections.Counter(
        len(json.load(open(f))["measures"])
        for f in glob.glob(f"{mdir}/norm/{PRIMARY}-{MAIN}-*.json")) or every
    if not first:
        sys.exit(f"merge_mvt: no readings in {mdir}/norm")
    return max(first, key=lambda n: (first[n], every[n], -n))


def run_merge(mdir, nr, v, nbars, barspec, files):
    out = f"{mdir}/merged/{v}.json"
    # the checker's flags (inkmap check --mdir), when present
    chk = [f"--checker={mdir}/check"] if os.path.isdir(f"{mdir}/check") else []
    subprocess.run(command("merge") + [str(nbars), v, out,
                                       f"--fuzzy-c={FUZZY_C}", f"--bar={barspec}"]
                   + chk + EXTRA + files,
                   check=True, capture_output=True)
    return json.load(open(out))


def agreement(d, name):
    win = [merge.key([(Fraction(e[0]), e[1], Fraction(e[2]), e[3], e[4], False)
                      for e in mm]) for mm in d["measures"]]
    r = [merge.key(mm) for mm in merge.load(name)]
    mp = d["maps"][os.path.basename(name)[:-5]]
    sung = [b for b in range(len(win)) if win[b] != ("R",)]
    ok = sum(1 for b in sung if mp[b] is not None and
             merge.pitches(r[mp[b]]) == merge.pitches(win[b]))
    return ok / max(1, len(sung))


def edition_check(d, files, out):
    """Full score (--voices): NBA = source, BGA = Gegenprobe.  needs_review
    also where (a) no NBA reading supports the winner ("nba_outvoted"), or
    (b) every BGA reading of the bar is complete, they agree in pitches and
    differ from the winner ("bga_conflict": an NBA misreading or a real
    variant of the editions).  Rhythm-only differences are left out (the
    BGA readings of 32nd runs are mostly incomplete bars), but rest against
    notes counts.  (c) the result has a wrong bar length ("bad_length").
    (d) the NBA reading of the bar has two voices or chords ("nba_layers").
    (e) homr and the map reader read the NBA staff with different pitches,
    the reader's bar complete ("homr_reader"; the reader in the vote, or only
    as a sign: MDIR/sign/nba-reader-V.json, aligned with the winners).  "bga_layers"
    (note only): BGA readings with a second voice where the NBA has none."""
    reads = {os.path.basename(f)[:-5]: [merge.key(mm) for mm in merge.load(f)] for f in files}
    merge.BARS = BARLENS
    # second layers of the BGA readings where the NBA has none (Nr. 62: the
    # BGA splits Org./Cont., the NBA prints one voice): note only
    layers = {}
    for f in files:
        n = os.path.basename(f)[:-5]
        f2 = f[:-5] + ".2.json"
        if is_cross(n) and os.path.exists(f2) and not os.path.exists(
                os.path.join(os.path.dirname(f), PRIMARY + n[n.index("-"):] + ".2.json")):
            layers[n] = json.load(open(f2)).get("layer_modes") or []
    # NBA readings whose bar has two voices / chords: homr's split of the
    # voices is unreliable (Nr. 54: organ note dropped or an octave off,
    # Nr. 62 BGA: notes of one voice in the other) -> always review
    nba_modes = {}
    for f in files:
        n = os.path.basename(f)[:-5]
        if is_primary(n):
            nba_modes[n] = json.load(open(f)).get("layer_modes") or []
    # sign readings (not in the vote): MDIR/sign/nba-reader-V.json, aligned
    # with the winners as merge.py aligns a reading
    v = os.path.basename(out)[:-5]
    wins = [merge.key([(Fraction(e[0]), e[1], Fraction(e[2]), e[3], e[4], False) for e in mm])
            for mm in d["measures"]]
    signs = {}
    for f in sorted(glob.glob(os.path.join(os.path.dirname(os.path.dirname(out)), "sign", f"*-{v}.json"))):
        rk = [merge.key(mm) for mm in merge.load(f)]
        idx = merge.align(rk, wins)[0]
        signs[os.path.basename(f)[:-5]] = [rk[i] if i is not None and i < len(rk) else None for i in idx]
    n = 0
    pre, sign = f"{PRIMARY}-{MAIN}-", f"{PRIMARY}-reader-"
    for b, r in enumerate(d["report"]):
        got = {k: reads[k][d["maps"][k][b]] for k in reads
               if d["maps"][k][b] is not None and d["maps"][k][b] < len(reads[k])}
        win = merge.key([(Fraction(e[0]), e[1], Fraction(e[2]), e[3], e[4], False)
                         for e in d["measures"][b]])
        nba = [k for k in got if is_primary(k)]
        bga = [got[k] for k in got if is_cross(k)]
        why = None
        if nba and not any(merge.pitches(got[k]) == merge.pitches(win) and
                           merge.rhythm(got[k]) == merge.rhythm(win) for k in nba):
            why = f"{PRIMARY}_outvoted"
        elif len(bga) >= 2 and all(merge.length_ok(k) for k in bga) and \
                len({merge.pitches(k) for k in bga}) == 1 and \
                merge.pitches(bga[0]) != merge.pitches(win):
            why = f"{CROSS}_conflict"
        elif len(bga) >= 2 and len({k == ("R",) for k in bga}) == 1 and \
                (bga[0] == ("R",)) != (win == ("R",)):
            # rest against notes: every BGA reading has notes where the
            # result rests, or the other way round (Nr. 54 Org. T. 117: the
            # NBA reading lost the organ voice, the BGA scans differ in pitch)
            why = f"{CROSS}_conflict"
        elif r.get("flag") == "bad-length":
            why = "bad_length"           # no reading gives a complete bar
        elif any(d["maps"][k][b] is not None and d["maps"][k][b] < len(lm)
                 and lm[d["maps"][k][b]] in ("voices", "chords")
                 for k, lm in nba_modes.items()):
            why = f"{PRIMARY}_layers"
        elif any(k.startswith(pre) and sg.get(sign + k[len(pre):]) is not None
                 and merge.length_ok(sg[sign + k[len(pre):]])
                 and merge.pitches(got[k]) != merge.pitches(sg[sign + k[len(pre):]])
                 for k in got
                 for sg in [{**got, **{n_: x[b] for n_, x in signs.items() if b < len(x)}}]):
            # homr and the map reader (reader v4, a second reading of the
            # same NBA staff) differ in pitches and the reader's bar has the
            # right length (Nr. 1-23: +76 marks, 12 of 13 wrong bars the
            # vote left unmarked)
            why = "homr_reader"
        two = sorted(k.split("-")[0] for k, lm in layers.items()
                     if d["maps"][k][b] is not None and d["maps"][k][b] < len(lm)
                     and lm[d["maps"][k][b]] in ("voices", "chords"))
        if two:
            r[f"{CROSS}_layers"] = two
        if why:
            r[why] = True
            r["needs_review"] = True
            n += 1
        elif r.get("unverified") and win == ("R",) and \
                all(k == ("R",) for k in got.values()):
            # a bar every reading reads as rest, with nothing for the detector
            # to check (second layer "<ID>.2" in a bar without a second voice)
            del r["unverified"]
            if (r.get("risk") or 0) < merge.REVIEW_RISK:
                r.pop("needs_review", None)
    json.dump(d, open(out, "w"), indent=1)
    return n


OPTIONS = ("time", "nbars", "time-changes", "parts", "cross-check", "voices", "movements",
           "nr", "primary", "cross", "main-engine", "weak", "fuzzy-c", "editions", "prefer")


def main():
    global PRIMARY, CROSS, MAIN, WEAK, FUZZY_C
    opts, pos = {}, []
    for a in sys.argv[1:]:
        if a.startswith("--"):
            k, _, val = a[2:].partition("=")
            if k not in OPTIONS:
                sys.exit(f"merge_mvt: no option --{k}\n\n" + __doc__.split("\n\n")[1])
            opts[k] = val
        else:
            pos.append(a)
    if len(pos) != 1:
        sys.exit(__doc__.split("\n\n")[1])
    mdir = pos[0].rstrip("/")
    nr = opts.get("nr") or os.path.basename(mdir)
    cfg = json.load(open(opts["movements"]))[nr] if "movements" in opts else {}
    PRIMARY = opts.get("primary", PRIMARY)
    CROSS = opts.get("cross", CROSS)
    MAIN = opts.get("main-engine", MAIN)
    if "weak" in opts:
        WEAK = tuple(x for x in opts["weak"].split(",") if x)
    FUZZY_C = opts.get("fuzzy-c", FUZZY_C)
    if "editions" in opts:
        merge.EDITION.update(x.split("=", 1) for x in opts["editions"].split(",") if x)
        EXTRA.append("--editions=" + opts["editions"])
    merge.PREFER = [x for x in opts["prefer"].split(",") if x] if "prefer" in opts \
        else [merge.edition(PRIMARY), merge.edition(CROSS)]
    EXTRA.append("--prefer=" + ",".join(merge.PREFER))
    time = opts.get("time") or cfg.get("time")
    if not time:
        sys.exit("merge_mvt: the metre is needed: --time=3/4, or --movements=FILE")
    from music21 import meter
    bar = Fraction(meter.TimeSignature(time).barDuration.quarterLength)
    # time changes inside the movement (recitatives in Nr. 7, 38, 40)
    changes = [t for t in opts["time-changes"].split(",") if t] if "time-changes" in opts \
        else sorted(set(cfg.get("time_changes", {}).values()))
    bars = [bar] + [Fraction(meter.TimeSignature(t).barDuration.quarterLength)
                    for t in changes]
    barspec = ",".join(str(b) for b in dict.fromkeys(bars))
    BARLENS.update(bars)
    os.makedirs(f"{mdir}/merged", exist_ok=True)
    review = {}
    # --voices=Tr1,Tr2,...: instruments of a full score, with the cross-check
    vl = "voices" in opts or "cross-check" in opts
    ids = opts.get("voices") or opts.get("parts")
    if vl:
        EXTRA.append("--risk-product")
    fz = [x.split("-") for x in FUZZY_C.split(",") if x]
    fz_src, fz_voice = {x[0] for x in fz}, {x[-1] for x in fz}
    for v in (ids.split(",") if ids else "".join(cfg.get("voices", "SATB"))):
        files = sorted(glob.glob(f"{mdir}/norm/*-{v}.json"))
        # full score: "orch_nbars" where the primary readings miss bars (Nr. 58:
        # the continuo's tied whole notes, homr reads 14 of 16 bars)
        nb = int(opts["nbars"]) if opts.get("nbars") else \
            (cfg.get("orch_nbars") if vl else None) or cfg.get("nbars")
        if not nb:
            nb = guess_nbars(mdir)
        d = run_merge(mdir, nr, v, nb, barspec, files)
        # quality gate for the weaker engines (homr readings always vote)
        keep = [f for f in files if not any(f"-{e}-" in f for e in WEAK)
                or agreement(d, f) >= 0.8]
        dropped = sorted(set(files) - set(keep))
        if dropped:
            d = run_merge(mdir, nr, v, nb, barspec, keep)
        if vl:
            edition_check(d, keep, f"{mdir}/merged/{v}.json")
        # review: bars where the readings disagree in pitches, or (among
        # readings with a complete bar) in rhythm
        reads = {os.path.basename(f)[:-5]: [merge.key(mm) for mm in merge.load(f)]
                 for f in keep}
        rev = []
        for b, r in enumerate(d["report"]):
            got = {n: reads[n][d["maps"][n][b]] for n in reads
                   if d["maps"][n][b] is not None}
            ps = {merge.pitches(k) for k in got.values()}
            if v in fz_voice and any(n.split("-")[0] in fz_src for n in got):
                # the --fuzzy-c readings cannot tell c from c# (BGA soprano/tenor
                # clef read by homr)
                ps = {tuple(p - 1 if p % 12 == 1 else p for p in x)
                      for x in ps}
            rs = {merge.rhythm(k) for k in got.values() if merge.length_ok(k)}
            if len(ps) > 1 or len(rs) > 1:
                r = dict(r)
                r["readings"] = {n: merge.fmt(k) for n, k in got.items()}
                rev.append(r)
        review[v] = {"nbars": nb, "dropped": [os.path.basename(f) for f in dropped],
                     "bars": rev}
        print(nr, v, "bars", nb, "readings", [os.path.basename(f)[:-5] for f in keep],
              "dropped", [os.path.basename(f)[:-5] for f in dropped],
              "differing bars", len(rev))
    json.dump(review, open(f"{mdir}/merged/review.json", "w"), indent=1,
              ensure_ascii=False)


if __name__ == "__main__":
    main()
