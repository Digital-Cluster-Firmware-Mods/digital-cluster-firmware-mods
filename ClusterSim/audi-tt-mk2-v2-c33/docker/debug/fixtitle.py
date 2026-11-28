#!/usr/bin/env python3
# fixtitle.py -> works around the emulation-only "title bar (clock row) disappears and never comes back" artefact.
# Cause: the keep-focus timer runs on wall-clock time (2 s) while the view-box animation is counted in FRAMES; at ~1 fps
# the timer expires first, the animation step counter [page+0x41F60] stays > 0 and update_view never calls
# set_title_info_hide(3) again. This resets the step counter and sets the title "visible" flag.
import sys, struct
sys.path.insert(0, "/stack")
from peeklib import page, rd, wr, i32, q, PAGE_LISTSTEP, PAGE_TITLE
p = page(); title = q(p + PAGE_TITLE)
print(f"before: anim step {i32(p + PAGE_LISTSTEP)}, title[672]={rd(title + 672, 1)[0]} [676]={rd(title + 676, 1)[0]}")
wr(p + PAGE_LISTSTEP, b"\0\0\0\0"); wr(title + 676, b"\x01"); print("title bar released")
