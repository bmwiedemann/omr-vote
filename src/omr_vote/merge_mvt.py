#!/usr/bin/env python3
"""Vote the four voices of one movement (NBA + BGA as Gegenprobe).

Usage: merge_mvt.py WORK/mvt/NR [--voices=ID,ID,...]

Readings: norm/nba-homr-V.json, norm/nba-aud-V.json, norm/bga-homr-V.json
(and any other norm/*-V.json).  Number of bars: "nbars" in movements.json
or the most frequent bar count of the NBA homr readings; bar length from
"time".  Audiveris and gamera-omr readings that agree in < 80 % of the sung
bars with the first result are dropped (quality gate, as for Nr. 1).
Writes merged/V.json and merged/review.json (bars where readings differ).
"""
import collections
import glob
import json
import os
import subprocess
import sys
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
from . import merge  # noqa: E402


BARLENS = set()   # bar lengths of the movement (for merge.length_ok)
EXTRA = []   # --voices (full score): risk as product over the editions


def run_merge(mdir, nr, v, nbars, barspec, files):
    out = f"{mdir}/merged/{v}.json"
    # E11 homr checker flags (mvt_pipeline.sh step `check`), when present
    chk = [f"--checker={mdir}/check"] if os.path.isdir(f"{mdir}/check") else []
    subprocess.run([sys.executable, "-I", f"{HERE}/merge.py", str(nbars), v, out,
                    "--fuzzy-c=bga-homr-S,bga-homr-T,bga2-homr-S,"
                    "bga2-homr-T", f"--bar={barspec}"]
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
        if n.startswith("bga") and os.path.exists(f2) and not os.path.exists(
                os.path.join(os.path.dirname(f), "nba" + n[n.index("-"):] + ".2.json")):
            layers[n] = json.load(open(f2)).get("layer_modes") or []
    # NBA readings whose bar has two voices / chords: homr's split of the
    # voices is unreliable (Nr. 54: organ note dropped or an octave off,
    # Nr. 62 BGA: notes of one voice in the other) -> always review
    nba_modes = {}
    for f in files:
        n = os.path.basename(f)[:-5]
        if n.startswith("nba"):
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
    for b, r in enumerate(d["report"]):
        got = {k: reads[k][d["maps"][k][b]] for k in reads
               if d["maps"][k][b] is not None and d["maps"][k][b] < len(reads[k])}
        win = merge.key([(Fraction(e[0]), e[1], Fraction(e[2]), e[3], e[4], False)
                         for e in d["measures"][b]])
        nba = [k for k in got if k.startswith("nba")]
        bga = [got[k] for k in got if k.startswith("bga")]
        why = None
        if nba and not any(merge.pitches(got[k]) == merge.pitches(win) and
                           merge.rhythm(got[k]) == merge.rhythm(win) for k in nba):
            why = "nba_outvoted"
        elif len(bga) >= 2 and all(merge.length_ok(k) for k in bga) and \
                len({merge.pitches(k) for k in bga}) == 1 and \
                merge.pitches(bga[0]) != merge.pitches(win):
            why = "bga_conflict"
        elif len(bga) >= 2 and len({k == ("R",) for k in bga}) == 1 and \
                (bga[0] == ("R",)) != (win == ("R",)):
            # rest against notes: every BGA reading has notes where the
            # result rests, or the other way round (Nr. 54 Org. T. 117: the
            # NBA reading lost the organ voice, the BGA scans differ in pitch)
            why = "bga_conflict"
        elif r.get("flag") == "bad-length":
            why = "bad_length"           # no reading gives a complete bar
        elif any(d["maps"][k][b] is not None and d["maps"][k][b] < len(lm)
                 and lm[d["maps"][k][b]] in ("voices", "chords")
                 for k, lm in nba_modes.items()):
            why = "nba_layers"
        elif any(k.startswith("nba-homr-") and sg.get("nba-reader-" + k[9:]) is not None
                 and merge.length_ok(sg["nba-reader-" + k[9:]])
                 and merge.pitches(got[k]) != merge.pitches(sg["nba-reader-" + k[9:]])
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
            r["bga_layers"] = two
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


def main():
    mdir = sys.argv[1].rstrip("/")
    nr = os.path.basename(mdir)
    cfg = json.load(open(os.path.join(HERE, "..", "movements.json")))[nr]
    from music21 import meter
    bar = Fraction(meter.TimeSignature(cfg["time"]).barDuration.quarterLength)
    # time changes inside the movement (recitatives in Nr. 7, 38, 40)
    bars = [bar] + [Fraction(meter.TimeSignature(t).barDuration.quarterLength)
                    for t in sorted(set(cfg.get("time_changes", {}).values()))]
    barspec = ",".join(str(b) for b in dict.fromkeys(bars))
    BARLENS.update(bars)
    os.makedirs(f"{mdir}/merged", exist_ok=True)
    review = {}
    # --voices=Tr1,Tr2,...: instruments of the full score (orch_pipeline.sh)
    vl = [a[len("--voices="):].split(",") for a in sys.argv[2:] if a.startswith("--voices=")]
    if vl:
        EXTRA.append("--risk-product")
    for v in (vl[0] if vl else "".join(cfg.get("voices", "SATB"))):
        files = sorted(glob.glob(f"{mdir}/norm/*-{v}.json"))
        # full score: "orch_nbars" where the NBA readings miss bars (Nr. 58:
        # the continuo's tied whole notes, homr reads 14 of 16 bars)
        nb = (cfg.get("orch_nbars") if vl else None) or cfg.get("nbars")
        if not nb:
            lens = [len(json.load(open(f))["measures"])
                    for f in glob.glob(f"{mdir}/norm/nba-homr-*.json")]
            nb = collections.Counter(lens).most_common(1)[0][0]
        d = run_merge(mdir, nr, v, nb, barspec, files)
        # quality gate for the weaker engines (homr readings always vote)
        keep = [f for f in files if not any(e in f for e in ("-aud-", "-gamera-"))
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
            if any(n.startswith("bga") for n in got):
                # BGA homr cannot tell c from c# (soprano/tenor clef)
                ps = {tuple(p - 1 if (v in "ST" and p % 12 == 1) else p for p in x)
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
