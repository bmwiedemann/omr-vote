# File formats

All files are JSON (UTF-8) unless said otherwise. Onsets and durations are in quarter
notes, written as strings of fractions (`"0"`, `"3/2"`, `"1/4"`), so nothing is
rounded. Pitches are sounding MIDI numbers; a rest has pitch `null`.

## Reading (one voice as one engine read it)

Written by `omr-vote norm` from MusicXML; any other tool can write it as well.

```json
{"measures": [
   [["0", 76, "1", false, "E5", false]],
   [["0", null, "1", false, null, false], ["1", 67, "1", false, "G4", false]]
 ],
 "systems": [0, 0], "nsys": 1, "shift": 0}
```

One measure is a list of events `[onset, midi, duration, tie, name, fermata]`:

| field | meaning |
|---|---|
| `onset` | position in the bar, in quarters from the bar's start |
| `midi` | sounding pitch, `null` for a rest |
| `duration` | in quarters |
| `tie` | `true` if the note is tied to the next one |
| `name` | spelling with octave (`"C#4"`, `"B-3"` = b flat), `null` for a rest |
| `fermata` | `true` if the note carries a fermata |

Only `measures` is needed for the vote; events may stop after `duration` (tie, name
and fermata are then taken as false/none). `systems` (the system number of every
measure), `nsys` and `shift` (the octave correction `norm` applied, in semitones) are
information. With `norm --layer`, `--shared` or `--modes` there is also
`layer_modes`: per measure how the voice was found on its staff (`voices`, `chords`,
`one_voice`, `empty`).

### File names

    <source>-<engine>-<voice>.json        nba-homr-S.json, bga2-aud-Vl1.json

- **source**: one scan or print. Several sources can be the same **edition** (two
  scans of one engraving); the vote counts per edition. `merge --editions=` maps
  sources to editions; a source in no table is its own edition.
- **engine**: whatever produced the reading (an OMR program, a model, a person).
- **voice**: the part. Neither source nor engine may contain a `-`.

## Voted voice (`merge`, `movement`)

`merged/<voice>.json`:

```json
{"voice": "T",
 "measures": [[["0", 56, "1", false, "G#3", false]], "..."],
 "report": [{"bar": 2, "winner": "A3/1 B3/1 C4/1/2 D4/1/2 G3/1", "flag": "weak", "...": "..."}],
 "align_cost": {"nba-homr-T": 1.9},
 "maps": {"nba-homr-T": [0, 1, 2, null, 3]}}
```

- `measures`: the result, in the reading format. Ties, spelling and fermatas are the
  majority of the readings that support the winning bar.
- `maps`: for every reading, which of its measures stands at each bar of the result
  (`null`: the reading has no measure for this bar, e.g. the engine merged two bars).
- `align_cost`: the alignment cost of every reading (0 = it equals the result).
- `report`: one entry per bar:

| field | meaning |
|---|---|
| `bar` | bar number, from 1 |
| `winner` | the winning bar in short form: `NAME/DURATION` per event, `r` = rest, `R` = an empty bar |
| `flag` | `null`, or `weak` (little support), `close` (the runner-up is near), `bad-length` (the bar does not fill the metre) |
| `pitch_score`, `rhythm_score` | support of the winner's pitches and rhythm, in editions (with the bonus for a correct bar length) |
| `candidates` | every distinct reading of the bar with its score and the readings that have it |
| `editions` | per edition, the bar that edition voted for |
| `checker_dropped` | readings a checker flagged in this bar and that were therefore left out |
| `checker_review` | the checker's doubts about the readings that support the winner |
| `detector_proposals` | the checker's own version of the bar, per reading (information only) |
| `risk` | probability that the winner is wrong, from the checker's risks of the supporting readings |
| `needs_review` | `true`: look at this bar (risk at or above 0.12, or `unverified`) |
| `unverified` | no checked reading supports the winner |
| `rerank`, `corrected` | set by the optional learned steps |

The last seven appear only with `--checker` or the learned steps. With
`movement --cross-check` a bar can also carry `<primary>_outvoted`,
`<cross>_conflict`, `<primary>_layers`, `<cross>_layers`, `bad_length` or
`homr_reader` as the reason for `needs_review` (see `omr-vote movement --help`).

`merged/review.json` (`movement`): per voice `{"nbars", "dropped", "bars"}`:
the readings the quality gate dropped, and the report entries of the bars where the
readings differ, each with `readings` = every reading's version of the bar.

## Checker flags (`--checker=DIR`)

`DIR/<reading>.flags.json`, one per reading, e.g. from `inkmap check` of inkmap-omr.
Keys are measure indices of that reading (from 0), as strings:

```json
{"recommended": ["pitch_clef", "missing_acc"],
 "bars": {"0": ["missed_note"], "3": ["missing_acc"]},
 "risk": {"0": 0.18, "3": 0.41},
 "review": {"3": ["acc_amb"]},
 "proposal": {"3": [["0", 62, "1"]]}}
```

- `bars`: the kinds of problem found per measure. A measure is left out of the vote
  only if one of its kinds is in `recommended`, and only while another reading of
  the bar remains.
- `risk`: probability that this reading of the measure is wrong.
- `review`: doubts that do not remove the reading but are reported.
- `proposal`: the checker's own version of a measure (`[onset, midi, duration]`).

All keys but `bars` are optional.

## Overrides for voices (`apply`)

A text file, one correction per line; ` #` (blank, then `#`) starts the reason, which
is copied into the output. A line that starts with `#` is a comment. Bar numbers are
those of the state after the lines before.

```
V BAR ONSET OLD NEW          change one pitch:  A 194 3/4 A4 A#4
V BAR set N/D N/D ...        replace the bar:   S 12 set E5/1 D5/1/2 C#5/1/2 B4/2~
                             (name or r, duration in quarters, ~ = tied on;
                             fermatas of the voted bar stay, by onset)
V BAR cut FIRST              keep the first note, fill the bar with a rest
V 0 shift N                  transpose the whole voice by N semitones
V BAR del                    delete the bar; later bars move one left
V BAR ins                    empty bar before BAR; the last bar (must be empty) drops
V BAR add                    empty bar before BAR; the voice grows by one
V BAR fermata ONSET on|off   set or remove a fermata
```

Output `OUT_DIR/<voice>.json`: `{"voice", "measures", "overrides"}`, the last being
the list of what was applied, with the reasons.

`review-map` then writes `MERGED_DIR/<voice>.review.json`: the report in the bar
numbers after `del`/`ins`/`add`, per bar `{"bar", "omr_bar", "winner", "risk",
"needs_review", "unverified", "override"}` (`needs_review` is cleared where a bar was
set by hand), and `shift_suspect` where a voice seems to be off by a bar against the
others.

## Staff reading with layers (`apply-staff`)

For keyboard staves and full scores, where a staff has several voices and chords:

```json
{"measures": [
  {"RH": [[["0", ["D5"], "1", false], ["1", ["F#4", "A4"], "2", false]]],
   "LH": [[["0", [], "4", false]]],
   "clefs": {"LH": [["3", "treble"]]}}]}
```

A measure maps staff names to voices; a voice is a list of events
`[onset, [pitch names], duration, tie]` (several names = a chord, none = a rest).
`clefs` is optional: clef changes inside the bar.

Overrides (the staff name comes first; `#` at the line start or after a blank starts
a comment):

```
RH 3 set D5/1 C#5/1 E5/2 | F#4+A4/2 G4/2   replace bar 3: voices separated by |,
                                           chord pitches joined by +, r = rest,
                                           s = a gap, ~ after the duration = tie
RH 0 shift 12                              transpose the staff
LH 22 clef 3:treble 9/2:bass               clef changes in the bar; `clef -` removes
Bc 10 tie                                  tie the bar's last note over the barline
ALL 5 insert                               empty bar before bar 5, in all staves
ALL 5 delete                               delete bar 5
```
