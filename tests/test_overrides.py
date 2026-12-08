#!/usr/bin/env python3
"""Every override operation of apply_overrides.py and piano_apply.py, and the bar
numbers of review_map.py after bars were deleted and inserted."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from omr_vote import command, piano_apply, review_map  # noqa: E402
from omr_vote.apply_overrides import parse_rules  # noqa: E402


def note(on, midi, name, dur="1", tie=False, ferm=False):
    return [on, midi, dur, tie, name, ferm]


def voice():
    """Five 2/4 bars: c d | e f(fermata) | g a | b c' | empty."""
    return [[note("0", 60, "C4"), note("1", 62, "D4")],
            [note("0", 64, "E4"), note("1", 65, "F4", ferm=True)],
            [note("0", 67, "G4"), note("1", 69, "A4")],
            [note("0", 71, "B4"), note("1", 72, "C5")],
            []]


def apply(rules, *extra, report=None):
    with tempfile.TemporaryDirectory() as d:
        os.mkdir(f"{d}/merged")
        json.dump({"voice": "S", "measures": voice(), "report": report or []},
                  open(f"{d}/merged/S.json", "w"))
        open(f"{d}/ovr.txt", "w").write(rules)
        r = subprocess.run(command("apply") + [f"{d}/merged", f"{d}/ovr.txt", f"{d}/out",
                                               *extra], capture_output=True, text=True)
        if r.returncode:
            return r
        res = json.load(open(f"{d}/out/S.json"))
        if report is not None:
            r = subprocess.run(command("review-map") + [f"{d}/merged", f"{d}/ovr.txt"],
                               capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
            res["review"] = json.load(open(f"{d}/merged/S.review.json"))
        return res


def main():
    v = voice()
    # one pitch, with its reason
    r = apply("S 1 1 D4 D#4   # the print has a sharp\n")
    assert r["measures"][0][1][:5] == ["1", 63, "1", False, "D#4"], r["measures"][0]
    assert r["overrides"] == [{"bar": 1, "onset": "1", "from": "D4", "to": "D#4",
                               "reason": "the print has a sharp"}]
    assert r["measures"][1:] == v[1:]
    # a pitch that is not there stops the run
    r = apply("S 1 1 E4 F4\n")
    assert r.returncode != 0 and "not found" in r.stderr
    # set: the whole bar; the fermata of the voted bar stays at its onset; a tie
    r = apply("S 2 set E4/1/2 r/1/2 G4/1~\n")
    assert r["measures"][1] == [["0", 64, "1/2", False, "E4", False],
                                ["1/2", None, "1/2", False, None, False],
                                ["1", 67, "1", True, "G4", True]], r["measures"][1]
    # fermata on / off
    r = apply("S 2 fermata 1 off\nS 1 fermata 0 on\n")
    assert r["measures"][1][1][5] is False and r["measures"][0][0][5] is True
    # cut: first note, then a rest to the bar's end (bar length 2 quarters)
    r = apply("S 3 cut G4\n", "2")
    assert r["measures"][2] == [["0", 67, "1", False, "G4", False],
                                ["1", None, "1", False, None, False]], r["measures"][2]
    r = apply("S 3 cut G4\n")
    assert r.returncode != 0 and "bar length" in r.stderr
    # shift: an octave keeps the spelling
    r = apply("S 1 1 D4 D#4\nS 0 shift 12\n")
    assert r["measures"][0][1][:5] == ["1", 75, "1", False, "D#5"], r["measures"][0]
    assert r["measures"][3][1][1] == 84
    # ... and is skipped when it would move a voice out of its range that is in it
    # (a soprano around f' is not moved down to f)
    r = apply("S 0 shift -12\n")
    assert r["measures"] == v and r["overrides"] == []
    # del: later bars move left, the length stays
    r = apply("S 2 del\n")
    assert r["measures"] == [v[0], v[2], v[3], [], []]
    # ins: an empty bar, the (empty) last bar drops; add: the voice grows
    r = apply("S 2 ins\n")
    assert r["measures"] == [v[0], [], v[1], v[2], v[3]]
    r = apply("S 2 add\n")
    assert r["measures"] == [v[0], [], v[1], v[2], v[3], []]
    r = apply("S 1 del\nS 2 ins\n")          # bar numbers: the state after the lines before
    assert r["measures"] == [v[1], [], v[2], v[3], []]

    # review_map: the report follows the bars
    rep = [{"bar": i + 1, "winner": w, "risk": k, "needs_review": k >= 0.12}
           for i, (w, k) in enumerate([("a", 0.01), ("b", 0.5), ("c", 0.3), ("d", 0.2),
                                       ("R", 0.0)])]
    r = apply("S 1 del\nS 2 ins\nS 3 set G4/1 A4/1   # checked\n", report=rep)
    bars = r["review"]["bars"]
    assert [b["omr_bar"] for b in bars] == [2, None, 3, 4, 5], bars
    assert [b["bar"] for b in bars] == [1, 2, 3, 4, 5]
    assert bars[1]["override"] == ["ins"] and bars[2]["override"] == ["set"]
    # bar 3 was set by hand: no review; the others keep the vote's word
    assert r["review"]["needs_review"] == [1, 4], r["review"]["needs_review"]
    rules = parse_rules(os.path.join(HERE, "..", "examples", "bwv248-05", "overrides.txt"))
    assert [(x[0], x[1], x[2]) for x in rules] == [("T", 1, "set"), ("T", 2, "set"),
                                                   ("T", 3, "set"), ("B", 9, "set"),
                                                   ("B", 13, "set")]
    assert review_map.map_report(rep, [("S", 2, "add", None, None, "")], "S")[4]["omr_bar"] == 4

    # staff readings with layers and chords
    with tempfile.TemporaryDirectory() as d:
        open(f"{d}/o.txt", "w").write(
            "RH 1 set D5/1 C#5/1 | F#4+A4/2~     # two voices, a chord\n"
            "LH 1 set r/2\n"
            "LH 0 shift 12\n"
            "LH 2 clef 1:treble\n"
            "RH 2 tie\n"
            "ALL 2 insert\n"
            "ALL 1 delete\n")
        s = {"measures": [{"RH": [[["0", ["C5"], "2", False]]], "LH": [[["0", ["C3"], "2", False]]]},
                          {"RH": [[["0", ["E5"], "2", False]]], "LH": [[["0", ["E3"], "2", False]]]}]}
        assert piano_apply.apply(s, f"{d}/o.txt") == 7
    assert s["measures"] == [
        {"RH": [], "LH": []},
        {"RH": [[["0", ["E5"], "2", True]]], "LH": [[["0", ["E4"], "2", False]]],
         "clefs": {"LH": [["1", "treble"]]}}], s["measures"]
    assert piano_apply.parse_voice("D5/1 s/1/2 F#4+A4/1/2~") == [
        ["0", ["D5"], "1", False], ["3/2", ["F#4", "A4"], "1/2", True]]
    print("ok")


if __name__ == "__main__":
    main()
