#!/usr/bin/env python3
# focus.py [box] -> give view box <box> (default 0 = centre) the focus (box+65 = 1).
# move_view_type_left/right only act on a focused box. passat focuses box 0 in on_init and drops the focus again after a
# wall-clock timer (2 s for box 0, 5 s for the side boxes). Under QEMU (~1 fps) the 40-frame view animation outlives
# that timer, so the next key finds no focused box and the centre view stays empty. This puts the focus back.
import sys
sys.path.insert(0, "/stack")
from peeklib import page, boxes, rd, wr, i32, PAGE_STATE
p = page(); bx = boxes(p)
i = int(sys.argv[1]) if len(sys.argv) > 1 else 0
print(f"state {i32(p + PAGE_STATE)} (8 = normal), {len(bx)} boxes, focus before:", [rd(x + 65, 1)[0] for x in bx])
wr(bx[i] + 65, b"\x01"); print("focus set on box", i)
