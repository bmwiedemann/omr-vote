# omr-vote

No optical music recognition engine reads a page of a score without mistakes, but
different engines, and the same engine on a different print of the same music, make
different mistakes. `omr-vote` puts several readings of one piece side by side,
**aligns them bar by bar, lets them vote**, and says for every bar how sure the result
is. What a person then corrects goes into a plain text file of overrides, each with
its reason, so the corrected text can be rebuilt from the readings at any time.

- **`norm`**: MusicXML from any engine becomes one voice as a list of measures.
- **`merge`**: the readings of one voice are aligned to each other (engines lose,
  split and merge bars) and vote per bar. Readings of the same print count together
  as one edition, so three engines on one scan do not outvote two other prints.
- **`movement`**: all voices of a directory of readings, with a quality gate for weak
  engines, a list of the bars where the readings differ, and optional cross-checks
  between two editions for full scores.
- **`apply`**, **`apply-staff`**: apply the overrides file.
- **`review-map`**: carry the vote's "look at this bar" list over to the bar numbers
  after bars were deleted or inserted by hand.
- **`compare`**: set a further edition against the voted result.

It reads no images. A checker that does (for example `inkmap check` of inkmap-omr) can
hand in which bars of which reading it distrusts; those readings are then left out of
that bar's vote and the result carries a risk per bar.

## Quick start

Needs Python ≥ 3.11 and `music21`. Nothing has to be installed: `bin/omr-vote` runs
from a checkout (`pip install -e .` gives an `omr-vote` command as well).

The example is a chorale of Bach's Weihnachtsoratorium (BWV 248 Nr. 5, 14 bars, four
voices) as two engines read it from three scans of two editions:

```sh
bin/omr-vote movement examples/bwv248-05 --time=4/4
#   -> examples/bwv248-05/merged/{S,A,T,B}.json and review.json
bin/omr-vote apply examples/bwv248-05/merged examples/bwv248-05/overrides.txt \
    examples/bwv248-05/out
bin/omr-vote review-map examples/bwv248-05/merged examples/bwv248-05/overrides.txt
bin/omr-vote --help
bin/omr-vote merge --help          # every command's manual
```

The readings are `norm/<source>-<engine>-<voice>.json`: sources `nba` (a scan of the
Neue Bach-Ausgabe), `bga` and `bga2` (two scans of the Bach-Gesellschaft edition,
one edition for the vote); engines `homr`, `aud` (Audiveris) and `homrf` (homr's
output normalised a second way, with the clef forced on every system). `check/` has
the flags a checker wrote for the homr readings.

What comes out for the tenor, bar 2:

```json
{"bar": 2, "winner": "A3/1 B3/1 C4/1/2 D4/1/2 G3/1", "flag": "weak",
 "checker_dropped": ["nba-homr-T"], "risk": 0.183, "needs_review": true,
 "editions": {"BGA": "A3/1 B3/1 C4/1/2 D4/1/2 G3/1",
              "NBA": "r/1 B3/1 C4/1/2 D4/1/2 G3/1"}}
```

One NBA reading was taken out by the checker, the other one starts with a rest, both
BGA scans agree on the notes: the BGA version wins, with little support, and the bar
is on the review list. (`overrides.txt` then records what the print says.)

From MusicXML to a reading:

```sh
bin/omr-vote norm page1.musicxml page2.musicxml --voice S -o norm/scanA-homr-S.json
bin/omr-vote norm full.mxl --part 2 --voice T -o norm/scanA-aud-T.json
```

## How the vote works

1. Every reading is a list of measures.
2. A template with the wanted number of bars is built from the best reading that
   already has that many.
3. Every reading is aligned to the template by dynamic programming: bars are matched
   by similarity of pitches and rhythm, with a cost for a bar the engine lost or
   added. A reading can so be one bar short in the middle and still vote everywhere
   else.
4. Per bar, pitches and rhythm are voted on separately and put together. Within an
   edition the engines vote first; every edition then has one vote. A bar that fills
   the metre gets a bonus. Ties go to the preferred editions.
5. Steps 3 and 4 are repeated with the result as the template.

Readings are files `<source>-<engine>-<voice>.json`. Which sources are the same
edition, and which editions win a tie, is set with `--editions=scanA=ED1,scanB=ED1`
and `--prefer=ED1,ED2`; the built-in table and the defaults of `movement`
(`--primary=nba --cross=bga --main-engine=homr --weak=aud,gamera`) are those of the
project the tools come from, and every one of them is an option.

The report per bar has the winner, the candidates with their support, each edition's
version, a flag (`weak`, `close`, `bad-length`) and, with a checker, a risk and
`needs_review`. All formats are described in [docs/formats.md](docs/formats.md).

## Overrides

```
T 2 set A3/1 B3/1 C4/1/2 D4/1/2 G3/1   # NBA
A 194 3/4 A4 A#4                        # the sharp is in both prints
B 0 shift 12                            # read an octave too low
S 17 del                                # the engine read a bar twice
```

One line per correction, the reason after ` #`. `apply` copies the voted voices and
applies the lines in order; nothing is edited in place, so a better reading or a
better vote later only needs a rerun. `apply-staff` does the same for staves with several voices
and chords (keyboard, full score).

## Commands

| command | module | what |
|---|---|---|
| `norm` | `norm` | MusicXML → one voice as measures; fixed clef and key, layers of a shared staff, octave correction |
| `merge` | `merge` | align and vote the readings of one voice |
| `movement` | `merge_mvt` | vote all voices of a directory; quality gate, review list, cross-checks |
| `apply` | `apply_overrides` | voted voices + overrides → corrected voices |
| `apply-staff` | `piano_apply` | overrides for staff readings with layers and chords |
| `review-map` | `review_map` | review list in the bar numbers after the overrides; voices shifted by a bar |
| `compare` | `compare` | a further edition against the result, bar by bar |

Each module's docstring is its manual (`omr-vote COMMAND --help`); the usage lines
there name the module file (`merge.py …`), which is the same as `omr-vote merge …`.

## Optional parts

- **Checker flags.** `merge --checker=DIR`; `movement` uses `MDIR/check/` when it is
  there. The format is in docs/formats.md; any tool can write it.
- **Learned steps.** `merge --rerank=MODEL` and `--correct=MODEL` call modules
  (`rerank`, `e2`, `editions`) that are not part of this package; they are looked for
  in the directory `OMR_VOTE_PLUGINS`. Both are off by default.

## Determinism

The same readings give the same bytes: `movement` takes the files in sorted order
(`merge` in the order given), nothing depends on the directory listing, the clock or
random numbers, and no absolute paths go into results.

## Origin

The modules were written for a new edition of Bach's Weihnachtsoratorium, where each
movement was read by several engines from several scans of two and more editions, and
moved here unchanged in what they compute (`ORIGIN`, `tools/from_partitur.py`): with
the defaults and the same metre and bar count, `movement` gives the same files as
before. Comments and docstrings still
speak of that project in places: NBA and BGA are its two main editions (Neue
Bach-Ausgabe, Bach-Gesellschaft), "Nr." a movement, `data/` the directory of the
corrected voices, `homr` and `aud` (Audiveris) the engines.

## Tests

```sh
for t in tests/test_*.py; do python -I "$t" || break; done
```

Plain asserts, no test framework and no network.

## Licence

GNU Affero General Public License, version 3 or later (`LICENSE`).
