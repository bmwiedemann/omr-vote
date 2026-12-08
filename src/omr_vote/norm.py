#!/usr/bin/env python3
"""Normalise OMR MusicXML output into a per-voice list of measures.

Usage:
  norm.py FILE [FILE...] -o OUT.json --voice S|A|T|B|<name> [--part N]
          [--clef C1 [--key N]] [--center MIDI] [--layer N] [--shared] [--modes]

Each FILE is parsed with music21; with --part N only part N is used,
otherwise all parts are concatenated (homr/oemer per-voice stacks).
Several FILEs are concatenated in the given order (stack pages).

Output JSON: {"measures": [[[onset, midi|null, dur, tie, name, fermata], ...], ...],
              "systems": [system number of every measure], ...}
onset/dur in quarter lengths as strings of fractions ("3/8").
Pitches are sounding MIDI numbers.  An octave correction is applied if
the median pitch is far from the voice's normal range (treble-8 tenor
clef read as treble clef, etc.): voices S, A, T, B (and E) have a built-in
centre (CENTER), --center MIDI gives one for any voice name, --center 0 turns
the correction off.  Other voice names (instruments) are left as read.
"""
import argparse
import json
import statistics
from fractions import Fraction

import music21 as m

# median pitch each voice is shifted towards (whole octaves).  Bass 54, not
# 50: solo bass movements sit around A3 (median 57), and 50 shifted every
# reading of them an octave down (Nr. 14/18/22/24/29/40/47/55/63 needed a
# hand override `B 0 shift 12`); 54 keeps choral basses (~50) and solo
# basses (~57) in place and still corrects true octave misreads (|d| > 6)
CENTER = {"S": 72, "A": 67, "T": 60, "B": 54, "E": 72}


def force_clef(part, true_clef, true_key=None, ignore_c=False):
    """homr sometimes misreads the old C clefs of later systems as F4/G2.
    All systems of a voice stack have the same clef, so notes read under a
    different clef are moved back to their staff position and re-read with
    the true clef; the key signature is applied again (explicit
    accidentals of such notes are lost)."""
    tc = m.clef.clefFromString(true_clef)
    cur = None
    fifths = 0
    first = None
    for i, mm in enumerate(part.getElementsByClass("Measure")):
        for c in mm.getElementsByClass(m.clef.Clef):
            cur = c
            if i == 0:
                first = c
        for k in mm.getElementsByClass(m.key.KeySignature):
            fifths = k.sharps
        if true_key is not None and fifths != true_key:
            # key signature misread (e.g. cut off by the crop): notes that
            # carry exactly the alteration of the misread key get the
            # alteration of the true key instead
            ks_read = m.key.KeySignature(fifths)
            ks_true = m.key.KeySignature(true_key)
            for n in mm.recurse().notes:
                for p in (n.pitches if n.isChord else [n.pitch]):
                    a_read = ks_read.accidentalByStep(p.step)
                    alt = p.accidental.alter if p.accidental else 0
                    if alt == (a_read.alter if a_read else 0):
                        a_true = ks_true.accidentalByStep(p.step)
                        p.accidental = m.pitch.Accidental(a_true.alter) if a_true else None
        if cur is None or (cur.sign == tc.sign and cur.line == tc.line):
            continue
        if ignore_c and cur.sign == "C" and cur is first:
            # NBA: a C clef is the incipit (original clef) in front of the
            # first system; homr reads the notes with the modern clef anyway.
            # Only the clef of the first measure of the first file: a C clef
            # of a later system is a misread (NBA Nr. 43 Ob. d'am. II, Vl. II
            # system 2 read in the tenor clef)
            continue
        ks = m.key.KeySignature(true_key if true_key is not None else fifths)
        for n in mm.recurse().notes:
            for p in (n.pitches if n.isChord else [n.pitch]):
                pos = p.diatonicNoteNum - cur.lowestLine
                dn = tc.lowestLine + pos
                q = m.pitch.Pitch()
                q.diatonicNoteNum = dn
                q.accidental = ks.accidentalByStep(q.step)
                p.step, p.octave, p.accidental = q.step, q.octave, q.accidental


def layer_source(mm, layer, shared):
    """Notes of one layer of a measure and how they were found.
    layer 1 = upper voice, 2 = lower voice.  homr writes two voices as
    <voice> 1/2; one voice with chords -> top / bottom note of each chord;
    one voice without chords: on a staff SHARED by two instruments both get
    it (unison, "a 2" - or one instrument resting: "one_voice"), on a staff
    of one instrument layer 2 is empty (rests).
    Returns (stream of notes and rests, mode, chord pick) with mode one of
    "voices", "chords", "one_voice", "empty"."""
    voices = [v for v in mm.voices if v.notesAndRests]
    if len(voices) >= 2:
        return voices[min(layer, len(voices)) - 1], "voices", None
    src = voices[0] if voices else mm
    chords = any(n.isChord for n in src.notesAndRests)
    if layer == 1:
        return src, ("chords" if chords else "one_voice"), "top"
    if chords:
        return src, "chords", "bottom"
    return (src, "one_voice", "top") if shared else (src, "empty", None)


def measures_of(part, first, layer=1, shared=False, modes=None):
    """Return list of (system_number, events); system numbers are counted
    from new-system marks, starting with `first` for the first measure.
    layer/shared: see layer_source (choir staves: layer 1 = the top voice;
    OMR sometimes splits a monophonic measure into voices).  modes: list
    that receives the layer mode of every measure."""
    out = []
    sysno = first - 1
    for k, mm in enumerate(part.getElementsByClass("Measure")):
        lay = list(mm.getElementsByClass(m.layout.SystemLayout))
        if k == 0 or any(getattr(x, "isNew", False) for x in lay):
            sysno += 1
        ev = []
        src, mode, pick = layer_source(mm, layer, shared)
        if modes is not None:
            modes.append(mode)
        if mode == "empty":
            out.append((sysno, [[Fraction(0), None,
                                 Fraction(mm.duration.quarterLength).limit_denominator(64),
                                 False, None, False]]))
            continue
        for n in src.notesAndRests:
            if n.duration.isGrace or n.quarterLength == 0:
                continue
            on = Fraction(n.offset).limit_denominator(64)
            du = Fraction(n.quarterLength).limit_denominator(64)
            tie = bool(n.tie is not None and n.tie.type in ("start", "continue"))
            ferm = any(isinstance(x, m.expressions.Fermata) for x in n.expressions)
            if n.isRest or not (n.isChord or hasattr(n, "pitch")):
                # rests; unpitched (percussion) notes from OMR count as rests
                ev.append([on, None, du, False, None, ferm])
            elif n.isChord:
                sel = (min if pick == "bottom" else max)(n.pitches, key=lambda p: p.midi)
                ev.append([on, sel.midi, du, tie, sel.nameWithOctave, ferm])
            else:
                ev.append([on, n.pitch.midi, du, tie, n.pitch.nameWithOctave, ferm])
        out.append((sysno, ev))
    return out


def parse(path):
    """music21 parse with a fix for Audiveris' <divisions>0</divisions>
    (written for systems that contain only measure rests)."""
    import re
    import zipfile
    if path.endswith(".mxl"):
        z = zipfile.ZipFile(path)
        name = [n for n in z.namelist()
                if n.endswith(".xml") and not n.startswith("META-INF")][0]
        text = z.read(name).decode("utf-8")
    else:
        text = open(path, encoding="utf-8").read()
    text = re.sub(r"<divisions>0</divisions>", "<divisions>1</divisions>", text)
    return m.converter.parse(text, format="musicxml")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("-o", required=True)
    ap.add_argument("--part", type=int)
    ap.add_argument("--voice", required=True)
    ap.add_argument("--center", type=int,
                    help="median pitch (MIDI) the voice is moved towards by whole "
                         "octaves; 0 = no octave correction (default: by --voice)")
    ap.add_argument("--clef", help="force this clef for all systems, e.g. C1")
    ap.add_argument("--key", type=int, help="true key signature (fifths) for --clef")
    ap.add_argument("--layer", type=int, default=1,
                    help="1 = upper voice / top note of chords, 2 = lower (full score)")
    ap.add_argument("--shared", action="store_true",
                    help="staff shared by two instruments: one voice without chords "
                         "belongs to both (unison)")
    ap.add_argument("--modes", action="store_true",
                    help="write layer_modes also for layer 1 of a single staff")
    ap.add_argument("--ignore-c-clefs", action="store_true",
                    help="with --clef: do not re-read notes under C clefs (NBA incipits)")
    a = ap.parse_args()
    meas, sysl, modes = [], [], []
    nsys = 0
    for f in a.files:
        s = parse(f)
        parts = [s.parts[a.part]] if a.part is not None else list(s.parts)
        for p in parts:
            if a.clef:
                force_clef(p, a.clef, a.key, a.ignore_c_clefs and f == a.files[0])
            res = measures_of(p, nsys, a.layer, a.shared, modes)
            if res:
                nsys = res[-1][0] + 1
            sysl += [r[0] for r in res]
            meas += [r[1] for r in res]
    pitches = [e[1] for mm in meas for e in mm if e[1] is not None]
    shift = 0
    center = CENTER.get(a.voice) if a.center is None else a.center
    if pitches and center:                # instruments: the clef decides
        med = statistics.median(pitches)
        shift = 12 * round((center - med) / 12)
    for mm in meas:
        for e in mm:
            if e[1] is not None:
                e[1] += shift
                if shift:
                    p = m.pitch.Pitch(e[4])
                    p.octave += shift // 12
                    e[4] = p.nameWithOctave
    if a.layer == 2 and not a.shared and "voices" not in modes and "chords" not in modes:
        print(a.o, "skipped: no second voice and no chords on this staff")
        return
    lay = {}
    if a.layer > 1 or a.shared or a.modes:
        # how each measure's layer was found; "one_voice" on a shared staff:
        # unison or one instrument resting -- not decidable from the notes
        lay = {"layer": a.layer, "layer_modes": modes}
    json.dump({"shift": shift, "systems": sysl, "nsys": nsys, **lay,
               "measures": [[[str(e[0]), e[1], str(e[2]), e[3], e[4], e[5]] for e in mm]
                            for mm in meas]},
              open(a.o, "w"))
    print(a.o, len(meas), "measures,", nsys, "systems, octave shift", shift)


if __name__ == "__main__":
    main()
