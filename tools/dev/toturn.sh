#!/bin/bash
# toturn.sh out.png : reload build/states/full_settings.sav, inject the current build, confirm the
# settings and wait for the player's first turn (scenario 1, Kakizaki); screenshot to out.png
cd "$(dirname "$0")/../.."
tools/emu/headless.sh stop; timeout 2 tail -f /dev/null
rm -rf build/inject_last
tools/emu/headless.sh build/nobunaga_tenshouki_puk_en.cue build/states/full_settings.sav
timeout 8 tail -f /dev/null
.venv/bin/python tools/emu/inject.py | tail -1
tools/emu/hpress.sh /dev/null Down Down Down Down X
timeout 28 tail -f /dev/null
tools/emu/hshot.sh "$1"
