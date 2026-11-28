#!/usr/bin/env python3
"""Fake MCU for the full stack (real qxservice + real passat).

- Creates PTYs and symlinks them as /dev/ttyS3 (MCU, 1.5 MBd on the car; qxservice hard-codes ttyS3, the <uart> section
  of qxservice.xml is never read), /dev/ttyS2 ("gun"/factory-test MCU), /dev/ttyS7 (IVI), /dev/BT_serial.
- Speaks the CProtocolMcu framing: AA hcrc dcrc pt cmd sub lenLo lenHi data  (CRC7, poly x^7+x^3+1, table below).
- Behaviour as in the car (reconstructed - the MCU firmware itself is obfuscated, so timing/contents are plausible, not measured):
    immediately: 262/263 versions, then 232 PING every second (qxservice answers 232 = 55)
    235 READ_MCU_DATA -> 236 reply (0x64 ACC/doors, 0x00 version, 0x71, 0x70, sub-commands 0x12 project name, 0x14 tank)
    147 CARSETTING_SET -> 148 echo (assumption)
    230 SYS_CONN (qxservice sends it once ALL apps did their handshake) -> data stream starts:
        233 ignition, 69/68 speed/rpm, 77 coolant, 79 fuel, 5 outside temp, 8 clock (both record layouts), 242 car connected
    (without SYS_CONN the stream starts anyway after MCU_CONN_TIMEOUT seconds)
- Control (line commands, ';' separated) via TCP 0.0.0.0:7300 and FIFO /tmp/mcu.ctl; client: mcuctl.py
    acc on|off|e4|e5        speed <kmh>      rpm <rpm>       coolant <C>    fuel <litres> [tank]   temp <C>
    time now|auto|HH:MM [YYYY-MM-DD]        odo <km>        gear <b0> [b1]
    wheel <up|down|left|right|ok|back|phone|style|code> [status]   (MCU 03/e0 -> hub 124; without status: 1 then 2)
    key <key>               passat PVRShell debug keyboard (FIFO /tmp/keys)
    sim on|off              261 demo mode (MCU 0b/31)
    raw <hubtype> <hex>     hub message: as MCU frame if the type maps to one, else directly into queue 128 (src 255)
    frame <cmd16hex> <hex> [pt]   raw MCU frame (cmd16 = sub*256+cmd, e.g. 2b01 = clock)
    set <item> <value-hex>        148 setting value [1, item, value]
    stream on|off   ping on|off   state   help
Env: MCU_ACC=on|off (initial), MCU_FAST_HZ (speed/rpm rate, 2), MCU_SLOW_S (rest, 2), MCU_CONN_TIMEOUT (20),
     MCU_VERBOSE=1 (log periodic frames too), MCU_PORT (7300), OUT (/out/svc), TZ, MCU_TIME_MODE=both|own|car,
     MCU_SCRIPT=/stack/scenario_drive.txt (timed commands, seconds after data-stream start)
"""
import os, sys, time, json, select, socket, struct, tty, ctypes

DIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("OUT", "/out/svc")
os.makedirs(OUT, exist_ok=True)

def _crc7_table():
    # Same table as in qxservice (CProtocolMcu) and passat (CSaveData): CRC-7, polynomial 0x09 (x^7 + x^3 + 1)
    t = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = ((c << 1) ^ 0x12) if c & 0x80 else (c << 1)
            c &= 0xFF
        t.append(c >> 1)
    return bytes(t)
TAB = _crc7_table()
MAP = json.load(open(os.path.join(DIR, "mcumap.json")))
H2M = {int(h): int(c, 16) for h, (c, n) in MAP["h2m"].items()}       # hub type -> cmd16 (hub->MCU direction)
M2H = {int(c, 16): (h, n) for c, (h, n) in MAP["m2h"].items()}       # cmd16 -> (hub type, name) for MCU->hub
HUB_TO_MCU = {}
for c, (h, n) in M2H.items():
    HUB_TO_MCU.setdefault(h, c)                                      # hub type -> cmd16 the MCU uses to send it
VERBOSE = os.environ.get("MCU_VERBOSE") == "1"
log = open(os.path.join(OUT, "uart.log"), "a", buffering=1)
T0 = time.monotonic()

def L(msg):
    log.write("%9.3f %s\n" % (time.monotonic() - T0, msg))

# ---------------- framing ----------------
def crc7(init, data):
    c = init & 0xFF
    for b in data:
        c = TAB[(b ^ (c << 1)) & 0xFF]
    return c

def xor(data):
    x = 0
    for b in data:
        x ^= b
    return x

def frame(cmd16, data=b"", pt=0x00):
    d = bytes(data)
    h = bytearray([0xAA, 0, 0, pt, cmd16 & 0xFF, cmd16 >> 8, len(d) & 0xFF, len(d) >> 8])
    h[2] = crc7(xor(d), d)                 # data CRC first
    h[1] = crc7(xor(h[2:8]), h[2:8])       # header CRC over bytes 2..7
    return bytes(h) + d

# ---------------- PTYs ----------------
ports, by_name = {}, {}
for p in ["ttyS3", "ttyS2", "ttyS7", "BT_serial"]:
    m, s = os.openpty()
    tty.setraw(s)
    path = "/dev/" + p
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    os.symlink(os.ttyname(s), path)
    os.set_blocking(m, False)
    ports[m] = {"name": p, "buf": bytearray(), "slave": s}
    by_name[p] = m
    L(f"PTY {path} -> {os.ttyname(s)}")

def tx(cmd16, data=b"", pt=0x00, port="ttyS3", quiet=False):
    fr = frame(cmd16, data, pt)
    try:
        os.write(by_name[port], fr)
    except OSError as e:
        L(f"{port} TX error {e}"); return
    if VERBOSE or not quiet:
        h = M2H.get(cmd16, ("?", "?"))
        L(f"{port} TX {cmd16 & 0xFF:02x}/{cmd16 >> 8:02x} hub{h[0]} {h[1]} data={bytes(data).hex()}")

# ---------------- vehicle state ----------------
ACC = {"on": 0xE1, "off": 0xE0, "e4": 0xE4, "e5": 0xE5}
st = {
    "acc": ACC.get(os.environ.get("MCU_ACC", "on"), 0xE1), "speed": 0.0, "rpm": 0, "coolant": 90.0, "fuel": 40, "tank": 55,
    "temp": 18.0, "odo": None, "gear": None, "time": "auto", "time_ofs": 0.0, "door": 0,
    "stream": True, "ping": True, "connected": False, "conn_reason": "", "t_conn": 0.0,
}
FAST = 1.0 / float(os.environ.get("MCU_FAST_HZ", "2"))
SLOW = float(os.environ.get("MCU_SLOW_S", "2"))
CONN_TIMEOUT = float(os.environ.get("MCU_CONN_TIMEOUT", "20"))
EEPROM_VER = b"TT8J_MCU_EMU_V1.00".ljust(0x60, b"\0")
settings = {}

def now_tuple():
    return time.localtime(time.time() + st["time_ofs"])

TIME_MODE = os.environ.get("MCU_TIME_MODE", "both")   # own | car | both
def time_data():
    t = now_tuple()
    return struct.pack("<HBBBBBB", t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec, 0)

def send_time(quiet=True):
    # Hub 8 (MCU 01/2b), 16 bytes = record 1 (0..7) + record 2 (8..15). passat (CTitleView::hubmsg_title_info_time,
    # CDbView::hubmsg_time, CVehicleDataView::hubmsg_time_date) picks a record depending on the saved setting "time source":
    #   0 "own clock" -> uses record 1 if year != 0xFFFF
    #   1 "vehicle"   -> accepts ONLY frames whose record 1 is all 0xFF and then uses record 2.
    # A frame with two valid records is dropped in mode 1 (= the "clock stays 00:00" bug). Default: send both kinds.
    one = time_data()
    if TIME_MODE in ("own", "both"):
        tx(0x2b01, one + one, quiet=quiet)
    if TIME_MODE in ("car", "both"):
        tx(0x2b01, b"\xff" * 8 + one, quiet=quiet)

def u8(v): return max(0, min(255, int(round(v))))

def send_state(fast=True, slow=True, quiet=True):
    if slow:
        tx(0x100b, bytes([st["acc"]]), quiet=quiet)                                   # 233 ignition
        tx(0x3206, bytes([u8((st["coolant"] + 48) / 0.75)]), quiet=quiet)             # 77 coolant: C = b*0.75-48
        tx(0x3406, bytes([u8(st["fuel"]), u8(st["tank"])]), quiet=quiet)              # 79 fuel: litres, tank size
        tx(0x1401, bytes([0x00, u8((st["temp"] + 50) * 2)]), quiet=quiet)             # 5 outside temp: C = b1*0.5-50
        send_time(quiet=quiet)                                                        # 8 clock
        tx(0x340b, b"\x01", quiet=quiet)                                              # 242 car connected
        if st["odo"] is not None:
            tx(0x1506, struct.pack("<I", int(st["odo"])), quiet=quiet)                # 70 odometer (scaling unconfirmed)
        if st["gear"] is not None:
            tx(0x1901, bytes(st["gear"]), quiet=quiet)                                # 6 gear
    if fast:
        on = st["acc"] in (0xE1, 0xE5)
        tx(0x1206, struct.pack("<H", int(st["speed"] * 100) if on else 0), quiet=quiet)  # 69 speed km/h*100
        tx(0x1106, struct.pack("<H", int(st["rpm"]) if on else 0), quiet=quiet)          # 68 rpm

def connect(reason):
    if st["connected"]:
        return
    st["connected"], st["conn_reason"], st["t_conn"] = True, reason, time.monotonic()
    L(f"*** data stream starts ({reason})")
    send_state(quiet=False)

# ---------------- replies to qxservice ----------------
def handle_rx(port, f):
    pt, cmd, sub = f[3], f[4], f[5]
    d = f[8:]
    ext, hub = (d[:8], d[8:]) if (pt & 0x20) and len(d) >= 8 else (b"", d)   # pt bit 5: first 8 data bytes = hub header bytes
    cmd16 = cmd | (sub << 8)
    hubs = [h for h, c in H2M.items() if c == cmd16]
    periodic = cmd16 == 0x030b and hub[:1] == b"\x55"
    if VERBOSE or not periodic:
        L(f"{port} RX {cmd:02x}/{sub:02x} pt={pt:02x} hub{hubs} ext={ext.hex()} data={hub.hex()}")
    if port != "ttyS3":
        return
    if cmd16 == 0x030b and hub[:1] == b"\x01":            # 230 SYS_CONN
        connect("SYS_CONN from qxservice")
    elif cmd16 == 0x030b and hub[:1] == b"\x00":          # 231 SYS_DISCONN
        st["connected"] = False; L("*** SYS_DISCONN -> data stream off")
    elif cmd16 == 0x200b and hub:                          # 235 READ_MCU_DATA -> 236
        if hub[0] == 1 and len(hub) >= 7:
            addr, n = struct.unpack_from("<HH", hub, 3)
            if addr == 0x64:
                content = bytes([st["acc"], st["door"]]) + bytes(max(0, n - 2))
            elif addr == 0x00:
                content = EEPROM_VER[:n] + bytes(max(0, n - len(EEPROM_VER)))
            elif addr == 0x71:
                content = b"\x01" + bytes(max(0, n - 1))
            else:                                          # 0x70 and anything else: zeros
                content = bytes(n)
            tx(0x200b, bytes([1, 0, 0]) + struct.pack("<HH", addr, n) + content[:n])
        elif hub[0] == 0x12:                               # project / car type name
            tx(0x200b, bytes([0x12, 0, 0]) + b"TT".ljust(17, b"\0"))
        elif hub[0] == 0x14:                               # fuel tank size
            tx(0x200b, bytes([0x14, 0, 0, u8(st["tank"])]).ljust(20, b"\0"))
    elif cmd16 == 0x8005 and len(hub) >= 3:                 # 147 CARSETTING_SET -> 148 echo (assumption)
        settings[hub[1]] = bytes(hub[2:])
        tx(0x8105, bytes([1]) + bytes(hub[1:]))

def parse(pi):
    b = pi["buf"]
    while True:
        i = b.find(b"\xAA")
        if i < 0:
            b.clear(); return
        if i > 0:
            del b[:i]
        if len(b) < 8:
            return
        n = b[6] | (b[7] << 8)
        if n > 312 or b[1] != crc7(xor(b[2:8]), b[2:8]):
            del b[:1]; continue
        if len(b) < 8 + n:
            return
        f = bytes(b[:8 + n]); del b[:8 + n]
        handle_rx(pi["name"], f)

# ---------------- direct hub message (fallback) and debug keyboard ----------------
libc = ctypes.CDLL(None, use_errno=True)
def hub_direct(typ, data):
    # QX::_ST_QXMSG: long mtype | u32 src | u32 dst | u32 type | u32 func | u32 time | ... | u16 len @78 | data @80
    q = libc.msgget(128, 0o1666)
    body = struct.pack("<IIIII", 255, 0, typ, 0, int(time.time())).ljust(70, b"\0") + struct.pack("<H", len(data)) + data
    msg = struct.pack("<q", 1) + body
    buf = ctypes.create_string_buffer(msg, len(msg))
    return libc.msgsnd(q, buf, len(msg) - 8, 0o4000) == 0

EV = {"esc": 1, "back": 14, "backspace": 14, "tab": 15, "enter": 28, "ok": 28, "space": 57, "up": 103, "down": 108, "left": 105, "right": 106}
for i, c in enumerate("1234567890"): EV[c] = 2 + i
for row, start in (("qwertyuiop", 16), ("asdfghjkl", 30), ("zxcvbnm", 44)):
    for i, c in enumerate(row): EV[c] = start + i
def debug_key(name):
    code = EV[name.lower()]
    try:
        fd = os.open("/tmp/keys", os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        raise RuntimeError("debug keyboard: /tmp/keys has no reader (is passat running?)")
    t = time.time(); sec, usec = int(t), int((t % 1) * 1e6)
    ev = lambda typ, c, v: struct.pack("<qqHHi", sec, usec, typ, c, v)
    os.write(fd, ev(1, code, 1) + ev(0, 0, 0) + ev(1, code, 0) + ev(0, 0, 0)); os.close(fd)

# steering-wheel / stalk codes (hub 124 byte 0). In the TT: long-up = 3, long-down = 4 (done by the MCU).
WHEEL = {"up": 1, "down": 2, "right": 3, "left": 4, "ok": 5, "back": 6, "phone": 7, "style": 8}

# ---------------- commands ----------------
def command(line):
    p = line.split()
    if not p:
        return "ok"
    c, a = p[0].lower(), p[1:]
    if c == "acc":
        st["acc"] = ACC[a[0]]; tx(0x100b, bytes([st["acc"]])); return f"ok acc {a[0]}"
    if c == "speed":
        st["speed"] = float(a[0]); send_state(slow=False, quiet=False); return f"ok speed {st['speed']}"
    if c == "rpm":
        st["rpm"] = int(float(a[0])); send_state(slow=False, quiet=False); return f"ok rpm {st['rpm']}"
    if c == "coolant":
        st["coolant"] = float(a[0]); tx(0x3206, bytes([u8((st["coolant"] + 48) / 0.75)])); return "ok"
    if c == "fuel":
        st["fuel"] = float(a[0]); st["tank"] = float(a[1]) if len(a) > 1 else st["tank"]
        tx(0x3406, bytes([u8(st["fuel"]), u8(st["tank"])])); return "ok"
    if c == "temp":
        st["temp"] = float(a[0]); tx(0x1401, bytes([0x00, u8((st["temp"] + 50) * 2)])); return "ok"
    if c == "odo":
        st["odo"] = int(a[0]); tx(0x1506, struct.pack("<I", st["odo"])); return "ok (scaling unconfirmed)"
    if c == "gear":
        st["gear"] = [int(x, 0) for x in (a + ["0"])[:2]]; tx(0x1901, bytes(st["gear"])); return "ok"
    if c == "time":
        if not a or a[0] in ("now", "auto"):
            st["time_ofs"] = 0.0
        else:
            hh, mm = map(int, a[0].split(":"))
            base = time.localtime()
            y, mo, dd = (map(int, a[1].split("-")) if len(a) > 1 else (base.tm_year, base.tm_mon, base.tm_mday))
            target = time.mktime((y, mo, dd, hh, mm, 0, 0, 0, -1))
            st["time_ofs"] = target - time.time()
        send_time(quiet=False); return "ok time " + time.strftime("%Y-%m-%d %H:%M", now_tuple())
    if c == "wheel":
        code = WHEEL[a[0]] if a[0] in WHEEL else int(a[0], 0)
        for s in ([int(a[1], 0)] if len(a) > 1 else [1, 2]):
            tx(0xe003, bytes([code, s]), quiet=False)
        return f"ok wheel {code:#x}"
    if c == "key":
        debug_key(a[0]); return f"ok key {a[0]}"
    if c == "sim":
        tx(0x310b, bytes([1 if a[0] == "on" else 0]), quiet=False); return "ok sim"
    if c == "raw":
        typ = int(a[0]); data = bytes.fromhex(a[1]) if len(a) > 1 else b""
        if typ in HUB_TO_MCU:
            tx(HUB_TO_MCU[typ], data, quiet=False); return f"ok raw {typ} as MCU frame {HUB_TO_MCU[typ]:04x}"
        return f"ok raw {typ} directly into queue 128" if hub_direct(typ, data) else "err msgsnd"
    if c == "frame":
        tx(int(a[0], 16), bytes.fromhex(a[1]) if len(a) > 1 else b"", int(a[2], 16) if len(a) > 2 else 0, quiet=False); return "ok frame"
    if c == "set":
        item = int(a[0], 0); val = bytes.fromhex(a[1]); settings[item] = val
        tx(0x8105, bytes([1, item]) + val, quiet=False); return "ok set"
    if c in ("stream", "ping"):
        st[c] = a[0] == "on"; return f"ok {c} {a[0]}"
    if c == "state":
        s = dict(st); s["acc"] = "%02x" % st["acc"]; s["time_now"] = time.strftime("%Y-%m-%d %H:%M:%S", now_tuple())
        s["uptime"] = round(time.monotonic() - T0, 1); return json.dumps(s)
    if c == "help":
        return __doc__.replace("\n", " | ")
    return "err unknown: " + c

# ---------------- control channels ----------------
srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("0.0.0.0", int(os.environ.get("MCU_PORT", "7300"))))
srv.listen(8); srv.setblocking(False)
clients = {}
FIFO = "/tmp/mcu.ctl"
try:
    os.mkfifo(FIFO)
except FileExistsError:
    pass
fifo = os.open(FIFO, os.O_RDWR | os.O_NONBLOCK)
fifo_buf = bytearray()

def run_lines(buf, reply=None):
    while b"\n" in buf:
        i = buf.index(b"\n"); line = buf[:i].decode("utf-8", "replace").strip(); del buf[:i + 1]
        for part in line.split(";"):
            part = part.strip()
            if not part:
                continue
            try:
                r = command(part)
            except Exception as e:
                r = f"err {part}: {e!r}"
            L(f"CTL {part} -> {r[:120]}")
            if reply:
                reply((r + "\n").encode())

# ---------------- scenario (MCU_SCRIPT): lines "<seconds after stream start> <command[; command]>" ----------------
scenario = []
if os.environ.get("MCU_SCRIPT") and os.path.exists(os.environ["MCU_SCRIPT"]):
    for line in open(os.environ["MCU_SCRIPT"], encoding="utf-8"):
        line = line.split("#")[0].strip()
        if line:
            t, _, c = line.partition(" ")
            scenario.append((float(t), c.strip()))
    scenario.sort(key=lambda x: x[0])
    L(f"scenario {os.environ['MCU_SCRIPT']}: {len(scenario)} steps")

# ---------------- main loop ----------------
tx(0x0ee0, b"IAP_EMU_1.0\0", quiet=False)        # 262 TEST_IAP_VER
tx(0x0fe0, b"APP_EMU_1.0\0", quiet=False)        # 263 TEST_APP_VER
t_ping = t_fast = t_slow = 0.0
last_min = -1
while True:
    now = time.monotonic()
    if st["ping"] and now - t_ping >= 1.0:
        t_ping = now; tx(0x030b, b"\x00", quiet=True)                    # 232 SYS_PING
    if not st["connected"] and now - T0 > CONN_TIMEOUT:
        connect(f"no SYS_CONN after {CONN_TIMEOUT:.0f} s")
    while scenario and st["connected"] and now - st["t_conn"] >= scenario[0][0]:
        run_lines(bytearray((scenario.pop(0)[1] + "\n").encode()))
    if st["connected"] and st["stream"]:
        if now - t_fast >= FAST:
            t_fast = now; send_state(slow=False)
        if now - t_slow >= SLOW:
            t_slow = now; send_state(fast=False)
        m = now_tuple().tm_min
        if m != last_min:
            last_min = m; send_time(quiet=True)
    rl = list(ports) + [srv, fifo] + list(clients)
    r, _, _ = select.select(rl, [], [], 0.05)
    for fd in r:
        if fd is srv:
            c, _ = srv.accept(); c.setblocking(False); clients[c] = bytearray()
        elif fd == fifo:
            try:
                fifo_buf += os.read(fifo, 4096)
            except BlockingIOError:
                pass
            run_lines(fifo_buf)
        elif fd in clients:
            try:
                data = fd.recv(4096)
            except OSError:
                data = b""
            if not data:
                clients.pop(fd); fd.close(); continue
            clients[fd] += data
            run_lines(clients[fd], fd.sendall)
        else:
            try:
                data = os.read(fd, 4096)
            except (BlockingIOError, OSError):
                continue
            ports[fd]["buf"] += data
            parse(ports[fd])
