#!/usr/bin/env python3
"""Stand-in for qxtrecorder (hub user 129) / zlink_demo (140) / qxota (141).

usage: fakeapp.py <hub-id> <name>

Why it is needed: qxservice only sends SYS_CONN to the MCU (-> the MCU starts its data stream) after ALL apps of its
<app_carplay> list did the 271 handshake, and passat itself needs the 271 from 129 (qxtrecorder = "VSPDU present",
page+0x41A7C) for start-up state 5 -> 6. The real apps need hardware (HDMI-in, CarPlay module), so we fake them:
  - 310 hello, 309 registrations (270, 292, 271; zlink_demo additionally 282/284/287 so qxservice forwards
    passat's video rectangle / video on-off / CarPlay type to it), 271 handshake with the program name
  - heartbeat: on every 270 from qxservice reply **270 func 2, 1 byte 00** - exactly like the originals
    (qxservice CAppMgr::ReplyHeartBeat). Replying 271 instead "works", but passat then treats every heartbeat as a
    new handshake (from 140: CMirrorView::carplay_shake -> sends 282 with MIRROR_RECT_MIN every second).
    FAKEAPP_HB=271 restores that old behaviour.
  - one instance per name (flock), because qxservice restarts apps after "killall -60".

zlink_demo only - FAKE_CARPLAY=connected (env or file /stack/fake_carplay): pretend a paired, running CarPlay session,
as zlink_demo reports it (hub 287 {3, 1, state+1}):
    287 03 01 01  "initialising"     287 03 00 <name>  phone name     287 03 01 03  "connecting %ls"
    287 03 01 04  "mirroring starts" 287 03 01 05  "mirroring active" (passat hides the spinner, start_mirror)
  (03 01 02 = "HU activation" would open the Wi-Fi setup in passat -> deliberately NOT sent)
  Triggered by passat's first message to zlink (287/284/282) or after FAKE_CARPLAY_DELAY s (90). The CarPlay *setup*
  window is a different thing: passat shows it when /mnt/UDISK/carplay/{.btlicense,sc_db.db,.zj_info} are missing -
  start.sh creates them when FAKE_CARPLAY=connected. FAKE_CARPLAY_NAME (default "iPhone").
"""
import ctypes, struct, time, sys, fcntl, os
ME, NAME = int(sys.argv[1]), sys.argv[2]
lock = open(f"/tmp/app_{NAME}.lock", "w")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(0)   # already running (qxservice restarts apps after killall)
libc = ctypes.CDLL(None, use_errno=True)
log = open(f"/out/svc/app_{NAME}.log", "a", buffering=1); T0 = time.monotonic()
qin, qout = libc.msgget(ME, 0o1666), libc.msgget(255, 0o1666)
def L(s): log.write("%8.3f %s\n" % (time.monotonic() - T0, s))
def send(typ, data=b"", flags=b"\x20\0\0\0", func=0):
    body = (struct.pack("<IIIII", ME, 0, typ, func, int(time.time())) + flags).ljust(70, b"\0") + struct.pack("<H", len(data)) + data
    msg = struct.pack("<q", 1) + body; buf = ctypes.create_string_buffer(msg, len(msg))
    return libc.msgsnd(qout, buf, len(msg) - 8, 0o4000)
send(310)
REG = (270, 292, 271, 282, 284, 287) if NAME == "zlink_demo" else (270, 292, 271)
for t in REG:
    send(309, struct.pack("<II", t, 0))
shake = NAME.encode() + b"\0"
HB = os.environ.get("FAKEAPP_HB", "270")
L(f"start, handshake -> {send(271, shake)}")

# ---- fake CarPlay session (zlink_demo only) ----
mode = os.environ.get("FAKE_CARPLAY", "")
if not mode and os.path.exists("/stack/fake_carplay"):
    mode = open("/stack/fake_carplay").read().strip()
cp_on = NAME == "zlink_demo" and mode == "connected"
cp_delay = float(os.environ.get("FAKE_CARPLAY_DELAY", "90"))
cp_name = os.environ.get("FAKE_CARPLAY_NAME", "iPhone").encode()
SEQ = [(b"\x03\x01\x01", "initialising"), (b"\x03\x00" + cp_name + b"\0", "name"), (b"\x03\x01\x03", "connecting"),
       (b"\x03\x01\x04", "mirroring starts"), (b"\x03\x01\x05", "mirroring active")]
cp = {"queue": [], "next": 0.0, "done": False}
def cp_start(reason):
    cp.update(queue=list(SEQ), next=time.monotonic(), done=True)
    L(f"CarPlay session starts ({reason})")
if cp_on:
    L(f"FAKE_CARPLAY=connected, name {cp_name.decode()}, at the latest after {cp_delay:.0f} s")

buf = ctypes.create_string_buffer(400); n = 0
while True:
    if cp_on:
        now = time.monotonic()
        if not cp["done"] and now - T0 >= cp_delay:
            cp_start(f"timeout {cp_delay:.0f} s")
        if cp["queue"] and now >= cp["next"]:
            d, what = cp["queue"].pop(0); r = send(287, d); cp["next"] = now + 1.5
            L(f"TX 287 {d.hex()} ({what}) -> {r}")
    r = libc.msgrcv(qin, buf, 328, 0, 0o4000 if cp_on else 0)   # IPC_NOWAIT only in CarPlay mode
    if r < 0:
        time.sleep(0.1); continue
    src, dst, typ = struct.unpack_from("<III", buf.raw, 8)
    if typ == 270:
        if HB == "271": send(271, shake)
        else: send(270, b"\x00", func=2)
        n += 1
        if n % 60 == 1: L(f"heartbeat #{n} answered")
    elif typ != 271:
        dl = struct.unpack_from("<H", buf.raw, 78)[0]; data = buf.raw[80:80 + min(dl, 64)]
        L(f"RX src={src} type={typ} data={data.hex()}")
        if cp_on and typ in (282, 284, 287):
            if typ == 287 and data[:2] == b"\x03\x01":
                cp_start(f"passat set_carplay_type {data[2] if len(data) > 2 else '?'}")
            elif not cp["done"]:
                cp_start(f"first message from passat (type {typ})")
