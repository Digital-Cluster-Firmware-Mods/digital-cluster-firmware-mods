#!/bin/sh
# key.sh "<mcuctl commands>" [seconds]
# Sends a key through the fake MCU and keeps re-focusing view box 0 while the view animation runs (emulation is too slow:
# the 2 s keep-focus timer expires before the 40-frame animation ends, step_view_container aborts and the centre view
# stays empty), then releases the title bar. Example: /stack/key.sh "wheel right" 45
python3 /stack/mcuctl.py "$1"
end=$(( $(date +%s) + ${2:-45} ))
while [ "$(date +%s)" -lt "$end" ]; do python3 /stack/focus.py >/dev/null 2>&1; sleep 1; done
python3 /stack/fixtitle.py >/dev/null 2>&1; python3 /stack/state.py
