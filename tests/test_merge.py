#!/usr/bin/env python3
"""Alignment and vote of merge.py: a lost bar, two bars read as one, majority of the
editions (not of the readings), tie-break order, the editions table, plug-in message."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from omr_vote import command, merge  # noqa: E402

N = {"C4": 60, "D4": 62, "E4": 64, "F4": 65, "G4": 67, "A4": 69, "B4": 71, "C5": 72}


def bar(*names):
    """A 4/4 bar of quarter notes."""
    return [[str(i), N[n], "1", False, n, False] for i, n in enumerate(names)]


TRUE = [bar("C4", "D4", "E4", "F4"), bar("G4", "A4", "B4", "C5"), bar("C5", "B4", "A4", "G4"),
        bar("F4", "E4", "D4", "C4"), bar("E4", "G4", "E4", "G4"), bar("D4", "F4", "D4", "F4")]


def keys(ms):
    return [merge.key([(e[0], e[1], e[2]) for e in m]) for m in ms]


def vote(readings, *opts, nbars=6):
    with tempfile.TemporaryDirectory() as d:
        files = []
        for name, ms in readings.items():
            files.append(os.path.join(d, name + ".json"))
            json.dump({"measures": ms}, open(files[-1], "w"))
        out = os.path.join(d, "out.json")
        r = subprocess.run(command("merge") + [str(nbars), "V", out, "--bar=4", *opts]
                           + sorted(files), capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return json.load(open(out))


def main():
    # alignment: a reading that lost bar 3, one that read bars 3 and 4 as one bar
    merge.BARS = {4}
    lost = TRUE[:2] + TRUE[3:]
    idx, cost = merge.align(keys(lost), keys(TRUE))
    assert idx == [0, 1, None, 2, 3, 4], idx
    assert cost == merge.GAP, cost
    fused = [[e[:] for e in TRUE[2]] + [[str(4 + i)] + e[1:] for i, e in enumerate(TRUE[3])]]
    merged = TRUE[:2] + fused + TRUE[4:]
    idx, _ = merge.align(keys(merged), keys(TRUE))
    assert idx[:2] == [0, 1] and idx[4:] == [3, 4], idx
    assert sorted(idx[2:4], key=str) == [2, None], idx    # one bar takes it, one is a gap

    # the vote repairs both: three editions, one of them complete
    d = vote({"x-e-V": TRUE, "y-e-V": lost, "z-e-V": merged})
    assert d["measures"] == TRUE
    assert d["maps"]["y-e-V"] == [0, 1, None, 2, 3, 4]
    assert [r["bar"] for r in d["report"]] == [1, 2, 3, 4, 5, 6]

    # editions vote, not readings: three engines on one source say A, two other
    # editions say B -> B
    a = [bar("C4", "D4", "E4", "G4")] + TRUE[1:]          # bar 1 differs (last note)
    d = vote({"nba-e1-V": a, "nba-e2-V": a, "nba-e3-V": a, "bga-e1-V": TRUE, "ros-e1-V": TRUE})
    assert d["measures"][0] == TRUE[0], d["report"][0]
    assert d["report"][0]["editions"]["NBA"] == "C4/1 D4/1 E4/1 G4/1"
    # ... and two scans of one print are one edition only when the table says so
    d = vote({"s1-e-V": a, "s2-e-V": a, "t-e-V": TRUE}, "--prefer=T")
    assert d["measures"][0] == a[0]                       # S1 + S2 against T
    d = vote({"s1-e-V": a, "s2-e-V": a, "t-e-V": TRUE}, "--editions=s1=S,s2=S", "--prefer=T")
    assert d["measures"][0] == TRUE[0]                    # S against T: a tie, T preferred
    assert set(d["report"][0]["editions"]) == {"S", "T"}

    # tie between two editions: NBA before BGA by default, --prefer changes it
    two = {"nba-e-V": a, "bga-e-V": TRUE}
    d = vote(two)
    assert d["measures"][0] == a[0] and d["report"][0]["flag"] == "close", d["report"][0]
    assert vote(two, "--prefer=BGA,NBA")["measures"][0] == TRUE[0]
    # unknown sources are editions of their own
    assert merge.edition("mainz-homr-S") == "MAINZ" and merge.edition("nba2-x-S") == "NBA"

    # a bar that does not fill the metre is flagged
    short = [bar("C4", "D4", "E4")] + TRUE[1:]
    d = vote({"x-e-V": short})
    assert d["report"][0]["flag"] == "bad-length", d["report"][0]

    # the learned steps are plug-ins: a clear message without them
    env = {k: v for k, v in os.environ.items() if k != "OMR_VOTE_PLUGINS"}
    r = subprocess.run(command("merge") + ["6", "V", os.devnull, "--rerank=none.npz"],
                       capture_output=True, text=True, env=env)
    assert r.returncode != 0 and "OMR_VOTE_PLUGINS" in r.stderr, r.stderr
    print("ok")


if __name__ == "__main__":
    main()
