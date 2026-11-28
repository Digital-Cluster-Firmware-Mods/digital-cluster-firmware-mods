#!/usr/bin/env python3
# peek.py r <hexaddr> [len] | peek.py w <hexaddr> <hexbytes> | peek.py sym <symbol>
# Raw memory access inside the running passat via fakehw.so's debug thread. A wrong address crashes passat.
import sys
sys.path.insert(0, "/stack")
from peeklib import peek, symbol
if len(sys.argv) >= 3 and sys.argv[1] == "sym":
    print(hex(symbol(sys.argv[2])))
else:
    print(peek(" ".join(sys.argv[1:])), end="")
