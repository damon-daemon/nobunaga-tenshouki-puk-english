#!/bin/bash
# tosettings.sh : fresh boot of the current build -> scenario 1, Kakizaki, settings screen;
# saves build/states/full_settings.sav (screenshot /tmp-free: build/dsh/settings.png)
cd "$(dirname "$0")/../.."
tools/emu/headless.sh stop; timeout 2 tail -f /dev/null
rm -rf build/inject_last
tools/emu/headless.sh build/nobunaga_tenshouki_puk_en.cue
timeout 25 tail -f /dev/null
tools/emu/hpress.sh /dev/null Return w w w Return w w w w w w w w w w   # title menu
tools/emu/hpress.sh /dev/null X w w X w w w X w w w    # new game, scenario 1, notice -> clan grid
tools/emu/hpress.sh /dev/null X w w X w w              # Kakizaki, yes (1/8)
tools/emu/hpress.sh /dev/null Z w X w w w              # done, yes -> settings
tools/emu/hshot.sh build/dsh/settings.png
tools/emu/hsave.sh build/states/full_settings.sav
