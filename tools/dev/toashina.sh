#!/bin/bash
# toashina.sh out.png : fresh boot of the current build -> scenario 1, Ashina Morikiyo (Aizu: land
# neighbours, Corps > War reaches the pre-battle screens), settings confirmed, first own turn;
# saves build/states/ashina_turn.sav and a screenshot to out.png
cd "$(dirname "$0")/../.."
tools/emu/headless.sh stop; timeout 2 tail -f /dev/null
rm -rf build/inject_last
tools/emu/headless.sh build/nobunaga_tenshouki_puk_en.cue
timeout 25 tail -f /dev/null
tools/emu/hpress.sh /dev/null Return w w w Return w w w w w w w w w w   # title menu
tools/emu/hpress.sh /dev/null X w w X w w w X w w w    # new game, scenario 1, notice -> clan grid
tools/emu/hpress.sh /dev/null Down Down Down Down Down Left Left Left Left Left Left   # Ashina
tools/emu/hpress.sh /dev/null X w w X w w              # choose, yes
tools/emu/hpress.sh /dev/null Z w X w w w              # done, yes -> settings
tools/emu/hpress.sh /dev/null Down Down Down Down X    # confirm the settings
timeout 45 tail -f /dev/null
tools/emu/hshot.sh "$1"
tools/emu/hsave.sh build/states/ashina_turn.sav
