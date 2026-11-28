#!/usr/bin/env python3
# state.py -> start-up state (8 = normal operation, steering keys work only then), view boxes (type, focus), title-bar step.
import sys
sys.path.insert(0, "/stack")
from peeklib import page, boxes, rd, i32, PAGE_STATE, PAGE_LISTSTEP
p = page()
print("state", i32(p + PAGE_STATE), "(8 = normal operation) | view-box anim step", i32(p + PAGE_LISTSTEP))
for i, x in enumerate(boxes(p)):
    print(f"box {i}: type {i32(x + 48)} focus {rd(x + 65, 1)[0]} enable {rd(x + 66, 1)[0]}")
