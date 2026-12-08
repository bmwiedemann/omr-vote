#!/usr/bin/env python3
"""The example (examples/bwv248-05) end to end: vote, overrides, review list; the same
bytes on a second run; the roles of the sources by option; the command table."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from omr_vote import cli, command  # noqa: E402

EX = os.path.join(HERE, "..", "examples", "bwv248-05")


def run(*args):
    r = subprocess.run(args, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


def digest(d):
    h = hashlib.sha256()
    for f in sorted(os.listdir(d)):
        h.update(f.encode() + b"\0" + open(os.path.join(d, f), "rb").read())
    return h.hexdigest()


def movement(d, *opts, rename=None):
    m = os.path.join(d, "m")
    shutil.rmtree(m, ignore_errors=True)
    os.mkdir(m)
    for sub in ("norm", "check"):
        shutil.copytree(os.path.join(EX, sub), os.path.join(m, sub))
    if rename:
        for sub in ("norm", "check"):
            for f in os.listdir(os.path.join(m, sub)):
                src = f.split("-")[0]
                if src in rename:
                    os.rename(os.path.join(m, sub, f),
                              os.path.join(m, sub, rename[src] + f[len(src):]))
    out = run(*command("movement"), m, "--time=4/4", *opts)
    return m, out


def main():
    # every command is a module with a manual
    for c, (mod, _what) in cli.COMMANDS.items():
        assert os.path.exists(os.path.join(HERE, "..", "src", "omr_vote", mod + ".py")), c
        assert "Usage" in run(*command(c), "--help"), c
    launcher = os.path.join(HERE, "..", "bin", "omr-vote")
    assert "movement" in run(sys.executable, "-I", launcher, "--help")

    with tempfile.TemporaryDirectory() as d:
        m, out = movement(d)
        rev = json.load(open(f"{m}/merged/review.json"))
        assert list(rev) == ["S", "A", "T", "B"]
        # the bar count comes from the readings: the primary readings say 14, 14, 15
        # and 15, and most readings of all sources say 14
        assert [x["nbars"] for x in rev.values()] == [14] * 4
        # the weak engine's tenor agrees too little with the first result
        assert rev["T"]["dropped"] == ["nba-aud-T.json"] and not rev["S"]["dropped"]
        t = json.load(open(f"{m}/merged/T.json"))
        assert len(t["measures"]) == 14
        b2 = t["report"][1]
        # bar 2: the checker took the NBA reading out, the BGA reading won, and the
        # bar is on the review list with the reason
        assert b2["checker_dropped"] == ["nba-homr-T"], b2["winner"]
        assert b2["winner"] == "A3/1 B3/1 C4/1/2 D4/1/2 G3/1" and b2["needs_review"]
        assert set(b2["editions"]) == {"NBA", "BGA"}
        assert "bars 14" in out and "nba-aud-T" in out
        first = digest(f"{m}/merged")

        # overrides and the review list in the corrected numbering
        out = run(*command("apply"), f"{m}/merged", f"{EX}/overrides.txt", f"{d}/out")
        assert "T 3 overrides" in out and "B 2 overrides" in out, out
        tv = json.load(open(f"{d}/out/T.json"))
        assert [e[4] for e in tv["measures"][0]] == ["G#3"]
        assert len(tv["overrides"]) == 3 and tv["overrides"][0]["reason"].startswith("NBA")
        run(*command("review-map"), f"{m}/merged", f"{EX}/overrides.txt")
        tr = json.load(open(f"{m}/merged/T.review.json"))
        assert tr["bars"][1]["override"] == ["set"] and 2 not in tr["needs_review"]

        # the same bytes again, and with the movement table instead of the options
        m, _ = movement(d)
        assert digest(f"{m}/merged") == first
        json.dump({"m": {"time": "4/4", "nbars": 14}}, open(f"{d}/mv.json", "w"))
        shutil.rmtree(f"{m}/merged")
        run(*command("movement"), m, f"--movements={d}/mv.json")
        assert digest(f"{m}/merged") == first

        # other source names: the roles come from the options, the result is the same
        m, _ = movement(d, "--primary=new", "--cross=old", "--editions=old2=OLD",
                        "--fuzzy-c=old-homr-S,old-homr-T,old2-homr-S,old2-homr-T",
                        rename={"nba": "new", "bga": "old", "bga2": "old2"})
        t2 = json.load(open(f"{m}/merged/T.json"))
        assert t2["measures"] == t["measures"]
        assert set(t2["report"][1]["editions"]) == {"NEW", "OLD"}
        assert t2["report"][1]["checker_dropped"] == ["new-homr-T"]
    print("ok")


if __name__ == "__main__":
    main()
