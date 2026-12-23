# Nobunaga no Yabou: Tenshouki with Power-Up Kit — English Translation

A fan translation of **Nobunaga no Yabou: Tenshouki with Power-Up Kit** (信長の野望・天翔記 with
パワーアップキット, Koei) for the PlayStation into English. *Tenshouki* is the sixth *Nobunaga's
Ambition*: you lead a clan in Sengoku-era Japan, govern your castles through your corps
commanders, train and recruit officers, deal with the other daimyo and the imperial court, and
fight field battles and sieges to unify the country. It was never released in English; the
Power-Up Kit edition adds scenarios, an officer editor and more.

> **This is a full machine translation.** All of the game's text was translated from
> Japanese by an AI model, not by a human translator, and it has not been
> proofread by a fluent Japanese speaker. Expect occasional mistranslations, awkward
> phrasing and inconsistent terms. Corrections are welcome.

> **Beta.** Versions 0.9.x are beta releases: the whole game is in English and the main map,
> the commands, diplomacy, field battles, sieges and saving have been played in an emulator, but
> not every event and ending has been seen in game yet. Please report text that is cut off,
> overlaps or reads wrongly (a screenshot helps).

This repository contains the English text and the tools that build the patch.
It does **not** contain the game, any of its data, or the Japanese script — you need
your own copy of the game.

## Screenshots

| | | |
|:-:|:-:|:-:|
| ![Title menu](docs/screenshots/01_title.png) | ![Scenario select](docs/screenshots/02_scenario.png) | ![Clan select](docs/screenshots/03_clan_select.png) |
| Title menu | Scenario select | Clan select |
| ![Main map](docs/screenshots/04_map.png) | ![Dialogue](docs/screenshots/05_dialogue.png) | ![Officer](docs/screenshots/06_officer.png) |
| Main map | Command result | Officer details |
| ![Biography](docs/screenshots/07_bio.png) | ![Help](docs/screenshots/08_help.png) | ![Before a battle](docs/screenshots/09_battle.png) |
| Biography | Help | Before a battle |

## What's translated

- All in-game text: dialogue, events and news, advisor reports, diplomacy and intrigue, notices,
  menus, forms, lists, the help screens, the 1,080 officer biographies, the settings, save/load
  and editor screens.
- Names: officers (with macrons: Hōjō, Mōri, Ōuchi), princesses, clans, castles, provinces,
  treasures and court titles. Names that do not fit their field use a short form.
- Text drawn as graphics: the title menu buttons, the scenario bars, the map's command cross
  and its tabs, the OK/NO buttons and the corps numbers.
- A proportional English font (original drawings) with word wrap; table columns laid out in
  pixels; Latin letters in the name entry screen.

Not translated: the title logo (kept as the original artwork) and the text inside the movies.

## Applying the patch (players)

1. Download the release zip (`Nobunaga_Tenshouki_PUK_English_v<version>.zip`) from the Releases
   page. It contains the patch `nobunaga_tenshouki_puk_en_v<version>.xdelta`, a `.cue` file and
   a README.txt.
2. You need an unmodified image of the Japanese disc (serial `SLPS-00980`) in the usual
   13-track BIN/CUE form (Redump). Only track 01 is patched:

   | Track 01 | |
   |---|---|
   | Size  | 314,318,928 bytes |
   | CRC32 | `7D36FE70` |
   | MD5   | `55e817cfd151e377c444c6e3e0ee8751` |
   | SHA-1 | `61d3630f3f4576dd315b9daba3fc7e250b2e81f7` |

   Tracks 02-13 (CD audio) are used unchanged; README.txt in the zip lists their checksums.
3. Apply the patch to track 01 with an xdelta tool, e.g.
   [Delta Patcher](https://github.com/marco-calautti/DeltaPatcher) or the command line:

   ```
   xdelta3 -d -s "Nobunaga no Yabou - Tenshouki with Power-Up Kit (Japan) (Track 01).bin" nobunaga_tenshouki_puk_en_v<version>.xdelta "Nobunaga no Yabou - Tenshouki with Power-Up Kit (English v<version>) (Track 01).bin"
   ```

4. Put the zip's `Nobunaga no Yabou - Tenshouki with Power-Up Kit (English v<version>).cue` next to
   the patched track 01 and the original tracks 02-13, and open the `.cue` in your emulator.

The patched disc has the same serial, so it uses the same memory card saves as the
Japanese game.

## Building from source

Requirements: Python 3.10+, `xdelta3` (for the patch file).

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt
# copy the 13 tracks + .cue of your disc into the repository folder as
#   nobunaga_tenshouki_puk_track01.bin ... nobunaga_tenshouki_puk_track13.bin
.venv/bin/python tools/setup.py      # checks the disc, extracts script/ from it
.venv/bin/python tools/build.py      # writes build/nobunaga_tenshouki_puk_en_track01.bin, a .cue and the .xdelta
```

`tools/setup.py` checks the disc's SHA-1 and generates `script/`, which pairs the
Japanese text from your disc with the English from `tl/`. `script/` and `build/` are
never committed. The build is reproducible: the same disc and sources give a
byte-identical patch.

To make a release package, run `.venv/bin/python tools/package.py <version>` after building:
it writes `release/Nobunaga_Tenshouki_PUK_English_v<version>.zip` with the versioned xdelta
patch, the `.cue` and a plain-text README.txt. No disc data is ever packaged.

## Repository layout

| Path | Contents |
|---|---|
| `tl/msg/` | English for the message files `MSG/MESSAGE.NB6` and `MSG/BFILE.NB6` (biographies), one file per block |
| `tl/help.txt` | English for the help screens (`MSG/HELPMES.BIN`) |
| `tl/progstr/` | English for strings in the game program, by address |
| `tl/names/` | English names: officers, castles, provinces, treasures, court titles |
| `tl/gfx.txt` | Text for the redrawn graphics |
| `tools/setup.py`, `tools/build.py` | Create `script/`; build the patched disc and the patch |
| `tools/tl.py` | Validates translations (`apply`, `show`, `check`, `stats`) |
| `tools/iso.py`, `msgfile.py`, `text.py`, `helpmes.py` | Disc image (ISO 9660, EDC/ECC), message file, text and help formats |
| `tools/progstr.py`, `cells.py`, `uipatch.py`, `fmtlimit.py` | Program strings, table columns, layout fixes, format-string limits |
| `tools/kanji.py`, `vwf.py`, `pixfont.py` | Frees the kanji font's RAM; proportional font (original drawings) and word wrap |
| `tools/names.py`, `namedict.py`, `bioheads.py`, `nameentry.py` | English names in the game; Latin name entry |
| `tools/gfx.py`, `latinfont.py`, `tinyfont.py` | Redraws the Japanese graphics from the disc with English text |
| `tools/asm.py` | Small MIPS assembler for the program patches |
| `tools/package.py` | Makes the release zip (patch + .cue + README.txt with checksums) |
| `tools/dev/`, `tools/emu/` | Development helpers (disassembly, DuckStation automation) |
| `docs/screenshots/` | README screenshots |

## Known issues

- Machine translation: some lines will read oddly, and terms may vary between messages.
- Many labels and names are abbreviated to fit the original fixed-width boxes (for example
  "Diplo.", "Instig.", short castle names and command words).
- Name entry offers Latin letters; names are limited to 8 letters for castles and 6 each for
  family and given names.
- Tested in DuckStation only.

## Credits

- Translation and hacking: [damon-daemon](https://github.com/damon-daemon)
- Nobunaga no Yabou: Tenshouki with Power-Up Kit © Koei Tecmo. This is an unofficial fan
  project, not affiliated with or endorsed by Koei Tecmo. Please support the official releases.

## License

The tools, fonts, documentation and English translation text in this repository
are released under the [MIT License](LICENSE). This covers only original work in
this repository: the game itself and all of its content (code, Japanese text,
graphics, audio) are copyright Koei Tecmo and are not included or licensed here.
