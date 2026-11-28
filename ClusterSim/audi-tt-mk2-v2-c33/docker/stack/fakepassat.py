#!/usr/bin/env python3
"""Stand-in for passat (hub user 128), used with -e TEST_FAKEPASSAT=1 to test qxservice + fake MCU without the CPU cost
of the real renderer. Registers like the real passat and logs everything that arrives on queue 128 to /out/svc/passat_rx.log.
Registration as captured from the real app: 310, 198x 309 (u32 type, u32 func; list in reg309.txt), 271 "passat",
4x 235 (read MCU data: 0x64/2, 0x00/0x60, 0x71/1, 0x70/1), 144 (eb 00 00)."""
import ctypes, struct, time, os, sys, fcntl
_lock = open("/tmp/fakepassat.lock", "w")
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(0)   # single instance

libc = ctypes.CDLL(None, use_errno=True)
OUT = "/out/svc"
log = open(f"{OUT}/passat_rx.log", "a", buffering=1)
T0 = time.monotonic()
ME, MGR = 128, 255
qin = libc.msgget(ME, 0o1666)
qout = libc.msgget(MGR, 0o1666)
EN = {}
for l in open("/stack/hubenum.txt"):
    k, _, v = l.strip().partition("=")
    if v and not k.startswith("eMSG_FUNC"):
        EN[int(v)] = k[5:]

def L(s):
    log.write("%8.3f %s\n" % (time.monotonic() - T0, s))

def send(typ, data=b"", func=0, flags=b"\0\0\0\0"):
    hdr = struct.pack("<IIIII", ME, 0, typ, func, int(time.time())) + flags
    body = hdr.ljust(70, b"\0") + struct.pack("<H", len(data)) + data
    msg = struct.pack("<q", 1) + body
    buf = ctypes.create_string_buffer(msg, len(msg))
    r = libc.msgsnd(qout, buf, len(msg) - 8, 0o4000)
    L(f"TX type={typ} {EN.get(typ,'?')} func={func} len={len(data)} data={data.hex()} -> {'ok' if r == 0 else ctypes.get_errno()}")

send(310)
for line in open("/stack/reg309.txt"):
    send(309, bytes.fromhex(line.strip()))
send(271, b"passat".ljust(16, b"\0"))
# 235 like passat: hdr[28] |= 0x20 (extended), hdr[29] = 0x08|3, hdr[31] = 100
F235 = bytes([0x20, 0x0B, 0x00, 100])
for addr, n in ((0x64, 2), (0x00, 0x60), (0x71, 1), (0x70, 1)):
    send(235, bytes([1, 0, 0, addr, 0, n & 0xFF, n >> 8, 0, 0]) + bytes(10), flags=F235)
send(144, bytes([0xEB, 0, 0]))

buf = ctypes.create_string_buffer(400)
last_shake = time.monotonic()
while True:
    r = libc.msgrcv(qin, buf, 328, 0, 0o4000)  # IPC_NOWAIT
    if r < 0:
        if time.monotonic() - last_shake > 1.0:
            send(271, b"passat".ljust(16, b"\0")); last_shake = time.monotonic()
        time.sleep(0.05)
        continue
    raw = buf.raw[:r + 8]
    src, dst, typ, func, ts = struct.unpack_from("<IIIII", raw, 8)
    dl = struct.unpack_from("<H", raw, 78)[0]
    data = raw[80:80 + dl]
    L(f"RX src={src} dst={dst} type={typ} {EN.get(typ,'?')} func={func} len={dl} hdr24={raw[24:80].hex()} data={data.hex()}")
    if typ == 270:   # heartbeat from qxservice -> answer 271 like passat does (otherwise killall -60 passat)
        send(271, b"passat".ljust(16, b"\0")); last_shake = time.monotonic()
