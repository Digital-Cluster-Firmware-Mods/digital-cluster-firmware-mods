"""Helpers for the passat debug channel of fakehw.so (/tmp/peek.cmd -> /tmp/peek.out).

The command file MUST be written atomically (tmp + rename): the reader thread in fakehw.so otherwise may read half a
line -> raw access to a wrong address -> SIGSEGV in passat.

Addresses: CGuiManager::sm_p_page (pointer to the CDashBoardPage singleton) is looked up in passat's ELF symbol table
(the V2 binary is not stripped), so it follows your build. The struct offsets below (PAGE_*) were found in the build
listed in README.md (passat sha256 f873b0f5...); if your passat differs, verify them before writing anything.
Never read page+X while the page pointer is still 0 (early boot) - that crashes passat.
"""
import os, struct, sys, time

PASSAT = os.environ.get("PASSAT_BIN", "/usr/qx/passat/passat")
PAGE_STATE = 0x41EC8       # int: start-up state machine, 8 = normal operation (keys only work in 8)
PAGE_VIEWFW = 0x41E50      # CViewFramework; view-box vector begin/end at +8/+16; box+65 = focus byte, box+48 = type
PAGE_LISTSTEP = 0x41F60    # int: view-box animation step counter (title bar stays hidden while > 0)
PAGE_TITLE = 0x41B30       # CTitleView*; title+676 = "title info visible" flag

def symbol(name, path=PASSAT):
    """st_value of a symbol from the ELF64 .symtab (no external tools needed)."""
    d = open(path, "rb").read()
    shoff, = struct.unpack_from("<Q", d, 0x28); shentsize, shnum = struct.unpack_from("<HH", d, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + i * shentsize) for i in range(shnum)]
    for s in secs:
        if s[1] != 2:            # SHT_SYMTAB
            continue
        strtab = secs[s[6]]; so, ss = strtab[4], strtab[5]
        for off in range(s[4], s[4] + s[5], 24):
            st_name, = struct.unpack_from("<I", d, off)
            end = d.index(b"\0", so + st_name)
            if d[so + st_name:end].decode("latin1") == name:
                return struct.unpack_from("<Q", d, off + 8)[0]
    raise SystemExit(f"symbol {name} not found in {path} (stripped binary?)")

def peek(cmd, tries=100):
    try: os.unlink("/tmp/peek.out")
    except FileNotFoundError: pass
    with open("/tmp/peek.cmd.new", "w") as f: f.write(cmd + "\n")
    os.rename("/tmp/peek.cmd.new", "/tmp/peek.cmd")          # atomic
    for _ in range(tries):
        if os.path.exists("/tmp/peek.out"): return open("/tmp/peek.out").read()
        time.sleep(0.05)
    raise SystemExit("no answer from the debug channel (passat not running / fakehw.so not preloaded?)")

def rd(a, n): return bytes.fromhex(peek(f"r {a:x} {n}").replace("\n", " "))
def q(a): return struct.unpack("<Q", rd(a, 8))[0]
def i32(a): return struct.unpack("<i", rd(a, 4))[0]
def wr(a, data: bytes): return peek(f"w {a:x} {data.hex()}")

_PAGE_PTR = None
def page():
    """Address of CDashBoardPage, or exits if passat is not that far yet."""
    global _PAGE_PTR
    if _PAGE_PTR is None:
        _PAGE_PTR = int(os.environ["PAGE_PTR"], 16) if os.environ.get("PAGE_PTR") else symbol("_ZN11CGuiManager9sm_p_pageE")
    p = q(_PAGE_PTR)
    if not p:
        raise SystemExit("page pointer = 0 (passat still booting)")
    return p

def boxes(p):
    b, e = struct.unpack("<QQ", rd(p + PAGE_VIEWFW + 8, 16))
    return [q(b + 8 * i) for i in range((e - b) // 8)]
