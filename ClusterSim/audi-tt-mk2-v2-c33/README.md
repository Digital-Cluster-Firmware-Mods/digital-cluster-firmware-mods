# TT 8J V2/C33 cluster – full-stack emulator

Runs the **unmodified V2/C33 cluster software** in one arm64 Docker container on a PC:

- **real `qxservice`**, started through the real boot chain `qxlaunch -w` → `launch.sh` → `qxservice`;
- **real `passat`**, which `qxservice` starts itself. A small `LD_PRELOAD` hook only adds the emulation environment;
- a **fake MCU** (`mcu.py`) on a PTY that is symlinked as `/dev/ttyS3`. It speaks the MCU UART protocol (`AA`-framed, CRC7) and sends what passat needs to boot, plus a live vehicle data stream;
- **stand-ins** for `zlink_demo` / `qxtrecorder` / `qxota`: handshake and heartbeat only;
- an **EGL shim**: the PowerVR/fbdev window becomes a Mesa *surfaceless* pbuffer (llvmpipe). Every `eglSwapBuffers` dumps the frame to `out/frame.rgba` (top-down RGBA 1920×720), and you convert it to PNG with `tools/rgba2png.mjs`.

What it is **not**: there is no GPU emulation. Rendering is software GL under QEMU user-mode emulation, so expect **about 1 fps** with ~4–7 host cores busy. Animations are frame-counted, so a 5-second animation in the car takes ~5 minutes here. There is no CarPlay/HDMI video. The MCU firmware itself is not emulated. Its replies are reconstructed from what qxservice and passat expect, so contents and timing are plausible but not measured.

**This package contains no vendor files** (no binaries, libraries, assets, MCU firmware, keys or passphrases). You need your own decrypted V2/C33 firmware.

Tested with the build whose binaries hash to
`passat sha256 f873b0f5f5e608b6f880fc83a7b19f3a1ae742349fd697889f1dff51664a347f` and
`qxservice sha256 2c83db86c097cfb4c62e67bdb4c5e5933d8cd695b102b680d0ee83282ed733d0`.
`build.sh` prints your hashes. The protocol and stack work on other builds too, but the struct offsets in `docker/debug/` and `tools/savedata.mjs` are build-specific.

---

## 1. Prerequisites

- **Docker with BuildKit/buildx** (Docker ≥ 23) and **arm64 emulation**. Docker Desktop has it built in. On a plain Linux/WSL Docker engine run this once:
  `docker run --privileged --rm tonistiigi/binfmt --install arm64`
- **Node ≥ 18**. You only need it for the host tools (`tools/*.mjs`, `live/`).
- **Your decrypted rootfs.** The update `gor.tar.bz2` is des3-encrypted (`openssl des3 -d -md sha256 -k "$FW_PASSPHRASE" -salt -in gor.tar.bz2 | tar -xz`; the passphrase is not included, use your own). Despite the name, the content is gzip-tar. Inside is `*.swu` (cpio), which contains the `rootfs` (ext4).

Get `usr/qx` and the libraries out of the rootfs. Use **one** of these:
```bash
# a) our extractor (no root, no dependencies)
node tools/fwextract.mjs swu tina-r818-evb2.swu ./fwimg          # -> ./fwimg/rootfs.ext4
node tools/fwextract.mjs extract ./fwimg/rootfs.ext4 ./fw          # -> ./fw/usr/qx, ./fw/usr/lib/<9 libs>
export FIRMWARE_ROOT=$PWD/fw
# b) loop mount (Linux / WSL2 as root)
sudo mkdir -p /mnt/ttfw && sudo mount -o loop,ro rootfs.ext4 /mnt/ttfw && export FIRMWARE_ROOT=/mnt/ttfw
# c) 7-Zip (reads ext4): 7z x rootfs.ext4 usr/qx usr/lib -o./fw && export FIRMWARE_ROOT=$PWD/fw
```
`build.sh` resolves symlinks in `usr/lib` inside the firmware tree, so a mounted image works as-is.

## 2. Build and run

```bash
chmod +x *.sh                                       # the zip was made on Windows and carries no exec bits
FIRMWARE_ROOT=/path/to/rootfs ./build.sh            # image "tt-v2-emu"; the firmware goes in via --build-context, nothing is copied here
./run.sh                                            # container "tt-v2-emu", output in ./out
cat out/frame.txt                                   # "<frame-no> 1920 720" - first frame ~10-60 s after start
node tools/rgba2png.mjs out/frame.rgba frame.png    # --alpha keeps alpha (0 = where the video layer would show)
```
`run.sh` env: `IMAGE`, `OUT_DIR`, `CPUS` (e.g. `CPUS=4`), `TZ` (container clock = cluster clock, default UTC), `SHIM_EVERY` (dump every Nth frame), and `EXTRA_ARGS` for more `docker run` options. Useful `-e` options:
`MCU_ACC=off` (start with ignition off), `MCU_SCRIPT=/stack/scenario_drive.txt` (timed demo drive), `FAKE_CARPLAY=connected`, `MCU_VERBOSE=1`, `KILLALL_REAL=1`, `QXSHIM_QUIET=1`, `PASSAT_ARGS`, `LP_NUM_THREADS=<n>` (llvmpipe threads), `DB_INIT=/out/db_data.bin`. To keep settings across runs, add `-v $PWD/qxlog:/media/qxlog`.
`-e TEST_FAKEPASSAT=1` replaces passat with a Python stand-in that only logs what it receives (`out/svc/passat_rx.log`). It is cheap and good for debugging the qxservice/MCU side.

Outputs in `out/`:

| File | Contents |
|---|---|
| `frame.rgba`, `frame.txt` | the latest frame |
| `log.txt` | passat stdout/stderr, including `[shim]`/`[fakehw]` lines |
| `msg.log` | every hub message passat sends or receives |
| `svc/uart.log` | MCU frames and control commands |
| `svc/console.txt` | qxservice console |
| `svc/msg.log` | qxservice's hub traffic |
| `svc/system.log` | every `system()` call qxservice makes |
| `svc/apps.log`, `svc/app_*.log`, `svc/killall.log` | stand-in apps and `killall` calls |

Stop with `docker stop -t 8 tt-v2-emu`. `start.sh` sends qxservice SIGINT, then stops passat and the stand-ins.

## 3. Driving it

```bash
docker exec tt-v2-emu python3 /stack/mcuctl.py "acc on; speed 120; rpm 3000; coolant 90; fuel 30 55; temp 5; time 10:30"
docker exec tt-v2-emu python3 /stack/mcuctl.py "wheel down; sleep 1; wheel ok; wheel ok 3; state"
docker exec tt-v2-emu python3 /stack/mcuctl.py help
```
Commands:

| Command | Effect |
|---|---|
| `acc on\|off\|e4\|e5` | ignition |
| `speed <kmh>`, `rpm <n>` | speed and engine speed |
| `coolant <C>`, `fuel <l> [tank]`, `temp <C>`, `odo <km>`, `gear <b0> [b1]` | other vehicle values |
| `time now\|HH:MM [YYYY-MM-DD]` | clock |
| `wheel <up\|down\|left\|right\|ok\|back\|phone\|style\|code> [status]` | stalk/wheel key. Without a status it sends 1 then 2 |
| `key <k>` | PVRShell debug keyboard |
| `sim on\|off` | demo mode (hub 261) |
| `raw <hubtype> <hex>` | sends an MCU frame if the type maps to one, otherwise injects straight into queue 128 |
| `frame <cmd16> <hex>` | raw MCU frame |
| `set <item> <hex>` | hub 148 setting value |
| `stream on\|off`, `ping on\|off`, `state` | data stream, ping, MCU state |

From the host, add `-p 127.0.0.1:7300:7300` and run `MCU_HOST=127.0.0.1 python3 docker/stack/mcuctl.py "…"`.

**Live console:** `TT_CONTAINER=tt-v2-emu node live/server.mjs` opens http://localhost:8787. It shows the latest frame (1 s poll) and has buttons for ACC, speed/rpm, stalk keys, the helpers and a raw command line. On Git Bash/Windows, set `MSYS_NO_PATHCONV=1` for every `docker exec … /stack/…` command.

**Debug helpers** (inside the container): `fakehw.so` runs a peek/poke thread in passat.
- `/stack/state.py`: start-up state and view boxes.
- `/stack/focus.py [box]`: puts the focus on a view box.
- `/stack/fixtitle.py`: releases the title bar.
- `/stack/key.sh "<mcuctl cmd>" [s]`: sends a key, keeps re-focusing during the view animation, then fixes the title bar.
- `/stack/peek.py r <addr> <len>`, `/stack/peek.py w <addr> <hex>`, `/stack/peek.py sym <symbol>`: raw access.

The V2 passat is not stripped, so `CGuiManager::sm_p_page` is read from its symbol table. The struct offsets come from the tested build.

**Settings** (passat factory default = Chinese UI, car type A3): `tools/savedata.mjs` edits `/media/qxlog/db_data.bin` and fixes its CRC7. Example: `docker cp tt-v2-emu:/media/qxlog/db_data.bin db.bin && node tools/savedata.mjs db.bin db.bin theme=a7 lang=2 cartype=1`, then stop the container, `docker cp` the file back and start it again. The file exists after the first run.

---

## 4. Gotchas we hit, and how they are solved

### 4.1 "passat opens /dev/fb0 and then never draws a frame"
Check these in order. The first one is the **likely cause for a V2 setup that hangs right after `/dev/fb0` with all threads waiting and no message queue activity**. We found it in the disassembly, but it is **not verified on your setup**.

1. **Stale POSIX semaphore `/sem_drm_sync`.** V2 passat wraps its whole EGL init (`PlatformContext::init`) in `sem_open("/sem_drm_sync", O_CREAT, 0644, 1)` + `sem_wait`, and only posts/unlinks it afterwards. If a run dies inside that window, `/dev/shm/sem.sem_drm_sync` stays at **0** and every later start blocks forever before frame 1.
   - Fix: delete `/dev/shm/sem.sem_drm_sync` before every start. `start.sh` and the passat launch hook both do this. `run.sh` also always creates a fresh container.
2. **The framebuffer ioctls must be answered.** passat's `get_screen_res` calls `FBIOGET_VSCREENINFO` on `/dev/fb0`, and it uses `EGL_DEFAULT_DISPLAY` only when the result is exactly **1920×720** (otherwise it uses display 1).
   - Fix: `fakehw.c` backs `/dev/fb0` with a memfd and answers `FBIOGET_VSCREENINFO`/`FBIOGET_FSCREENINFO` (1920×720×32, `yres_virtual` 1440). `FBIOPUT_VSCREENINFO`, `FBIOPAN_DISPLAY` and `FBIOBLANK` return 0.
   - `/dev/disp` (Allwinner display/backlight) is redirected to `/dev/null`, and all ioctls on it return 0.
3. **The EGL layer has to be replaced, not just pointed at Mesa.** passat `dlopen`s the unversioned `libEGL.so` / `libGLESv2.so`. The shim directory provides `libEGL.so` (our shim) and `libGLESv2.so` → Mesa. The PVR "NullWS" path then calls `eglCreateWindowSurface(dpy, cfg, 0 /*NULL window*/, …)`, which Mesa cannot do. The shim fixes it like this:
   - `eglGetDisplay(*)` → `eglGetPlatformDisplayEXT(EGL_PLATFORM_SURFACELESS_MESA)`.
   - `eglChooseConfig`: `SURFACE_TYPE` is forced to `PBUFFER_BIT`, and `NATIVE_RENDERABLE`/`NATIVE_VISUAL_TYPE` are dropped. Without this you get **0 configs**.
   - **`EGL_ALPHA_SIZE ≥ 8`** is enforced, because passat clears with alpha 0 where the video layer should show.
   - `eglGetConfigAttrib(SURFACE_TYPE)` also reports `WINDOW_BIT`.
   - The window surface becomes a 1920×720 pbuffer.
   - `eglSwapInterval`/`eglSurfaceAttrib` always succeed.
   - The `[shim]` lines in `out/log.txt` show each step. A healthy start looks like: `eglGetDisplay -> surfaceless`, `eglChooseConfig -> 1 (10 configs)`, `eglCreateWindowSurface -> pbuffer 1920x720`, `frame 1`.
4. **`/dev/input/event1` must not block.** This is only the PVRShell debug keyboard. If you map it to a FIFO, open it `O_RDWR`, because `O_RDONLY` blocks until a writer appears. EVIOCG* ioctls have to "succeed".
5. **Run passat from `/usr/qx/passat`** under its own name. It finds `Assets/` relative to its executable and cwd, and qxservice manages it by name (`pgrep`/`killall passat`).

### 4.2 Frames come out, but it stays at the intro/dimmed car (start-up state machine)
passat's start-up state lives at `[page+0x41EC8]` and runs 4 → 5 → 9 → (ACC on) 6 → 7 → **8 = normal operation**. **Steering keys only work in state 8.** Under QEMU that is roughly 300 frames after `acc on`.
- Step **5 → 6** needs both of these:
  - ACC = `E1` or `E5` (hub 233, and the 236 reply to address 0x64);
  - a **271 handshake from hub user 129 (`qxtrecorder`)** (passat sets "VSPDU present", page+0x41A7C).
- So **without qxservice and the stand-in apps, passat never leaves the intro**, however perfect the display shim is.
- Keys are also ignored while any view animation is running (`update_finished()`).

### 4.3 qxservice requirements
- **MCU port:** it opens **`/dev/ttyS3` at 1 500 000 Bd, hard-coded**. The `<uart>` section of `qxservice.xml` (ttySC7 …) is never read. `CSerial::Open` checks `isatty`, so use a **PTY**, not a FIFO or file. It also opens `/dev/ttyS2` (factory-test "gun" MCU). `mcu.py` creates ttyS3, ttyS2, ttyS7 and BT_serial.
- **Libraries:** it needs `libglib/gio/gobject/gmodule-2.0.so.0`, `libjson-c.so.4`, `libpcre.so.1`, `libffi.so.6`, `libsbc.so.1` and `libasound.so.2` from the rootfs. Debian's sonames differ. They are copied to `/opt/qxlibs`.
- **Starting passat:** it uses `system("/usr/qx/passat/passat &")`. `qxshim.so` (preloaded into qxservice only) rewrites that into the emulation command line and starts passat only if none is running.
- **Apps and handshake:** apps come from `<app_carplay>`: passat, `zlink_demo` (3 s), `qxtrecorder` (4 s), `qxota` (8 s).
  - Every app must send `310` hello, `309` registrations and a **`271` handshake** carrying its name.
  - **Only when all four have shaken hands** does qxservice send **SYS_CONN** (hub 230 → MCU frame `0b/03` data `01`) to the MCU. The fake MCU starts its data stream on that, with a fallback after 20 s.
  - qxservice answers passat's first 271 with **`292 USR_MACH_AUTH = 01`** (licensed; hides the licence logo).
- **Heartbeat:** qxservice sends `270` (~1/s) to each app.
  - passat answers `271 "passat"`.
  - The real zlink/qxtrecorder answer **`270` with func 2 and one byte `00`**, and the stand-ins do the same. If a stand-in answers `271` instead, passat treats every heartbeat as a new handshake; from 140 it re-sends the CarPlay rectangle (hub 282, MIN size) every second.
- **killall loops:** an app that misses heartbeats gets `killall -60 <app>` and is restarted. Under QEMU passat answers late, so qxservice keeps "restarting" it, which kills the slow passat again and again. We avoid that in two ways:
  - `/usr/bin/killall` is replaced by a logger (`KILLALL_REAL=1` makes it real);
  - the launch hook refuses a second passat;
  - the stand-ins are single-instance (flock).

  With the correct heartbeat replies, `out/svc/killall.log` stays empty.
- **Harmless noise:** `upgrade_all.sh: Syntax error "("` appears because it wants busybox ash and Debian's `/bin/sh` is dash.

### 4.4 What the fake MCU must answer
- **At power-up:** 262/263 (IAP/app version), then **232 PING** every second (qxservice replies 232 = `55`).
- **passat's start-up reads:** passat sends four **235 READ_MCU_DATA** requests (`[0]=01`, addr u16 at [3], len u16 at [5]). Each needs a **236** reply with the same header and the content from byte 7:

  | Address / length | Reply content |
  |---|---|
  | 0x64/2 | ACC, doors |
  | 0x00/0x60 | 96-byte MCU version |
  | 0x71/1 | ≠ 0 |
  | 0x70/1 | 0 |

  After those, passat sends sub-requests **0x12** (project / car-type name, ASCII from [3]) and **0x14** (tank litres at [3]).
- **147 → 148:** settings writes are echoed as **148 `[1, item, value…]`**. 148 is also how the MCU fills the settings list. Without it the settings menu is empty, and `mcuctl set <item> <hex>` sends one.
- **Hub 8 (clock), 16 bytes = two records** (`u16 year, mon, day, h, m, s, 0`). Which record passat reads depends on the saved "time source":
  - "own clock": record 1, if year ≠ 0xFFFF;
  - "vehicle": **only frames whose record 1 is all `FF`**, then record 2. A frame with two valid records is dropped, and the clock stays at 00:00.

  `mcu.py` therefore sends both frame kinds (`MCU_TIME_MODE=both|own|car`).
- **Data stream** after SYS_CONN, with the MCU cmd/sub for each:

  | Hub | Signal | MCU cmd/sub | Encoding |
  |---|---|---|---|
  | 69 | speed | `06/12` | u16 km/h×100 |
  | 68 | rpm | `06/11` | u16 |
  | 233 | ignition | `0b/10` | E1 on / E0 off / E4 / E5 |
  | 77 | coolant | `06/32` | °C = b×0.75−48 |
  | 79 | fuel | `06/34` | litres, tank |
  | 5 | outside temp | `01/14` | °C = b1×0.5−50 |
  | 242 | car connected | `0b/34` | `01` |

  The full hub-type ↔ MCU-command map is in `docker/stack/mcumap.json`, and the enum names are in `hubenum.txt`.
- **Frame format:**
  ```
  AA hcrc dcrc pt cmd sub lenLo lenHi data
  dcrc = crc7(init = xor(data), data)
  hcrc = crc7(init = xor(b[2..7]), b[2..7])
  crc7: c = T[(b ^ (c << 1)) & 0xFF]   (T = CRC-7 table, poly 0x09; generated in mcu.py)
  ```
  `pt` bit 5 means the first 8 data bytes are hub-header bytes. qxservice converts frames to hub messages 1:1 (sender 131), so the payload is identical.

### 4.5 Input path (steering wheel / stalk)
Real keys do **not** go through `/dev/input`. The MCU reads CAN and sends frame **`cmd 03 / sub e0`, data `[code, status]`**. qxservice forwards it unchanged as **hub 124** to passat (`CDashBoardPage::hubmsg_wheel_test_mcu`). `/dev/input/event1` is only the PVRShell developer keyboard.

**Status:** 1 = pressed, 2 = released (short), 3 = long. The long-press detection happens in the MCU.

| Code | Action | Reacts on status |
|---|---|---|
| 1 | up | 2 or 3 |
| 2 | down | 2 or 3 |
| 5 | OK (long = change style) | 2 or 3 |
| 6 | back | 1 or 3 |
| 3 / 4 | previous/next view; direction depends on settings | 1 or 3 |
| 7 | phone | |
| 8 | style | |
| 0xA0/0xA1 | trip-reset button; hold 2 s = settings page | |
| 0xA2/0xA3 | brightness | |

On the TT stalk the MCU turns **long up / long down into codes 3 / 4**. This is derived, not measured. Hub 24 (key mode) only shows a hint and does not change navigation.

### 4.6 View-box focus and the title-bar stall (emulation artefacts)
- **View-box focus:** left/right only act on a view box that has focus (box+65). passat focuses box 0 in `on_init` and drops the focus again after a **wall-clock** timer (2 s centre, 5 s sides).
- **Title-bar stall:** the view-switch animation is counted in **frames** (~40). At ~1 fps the timer expires mid-animation, and two things go wrong:
  - the next key finds no focused box, so the centre view stays empty;
  - the animation step counter `[page+0x41F60]` stays > 0, so `set_title_info_hide(3)` is never called again and the clock/title bar disappears for good.
- **Workarounds:**
  - `focus.py` before a key;
  - `key.sh` re-focuses every second during the animation;
  - `fixtitle.py` resets the step counter and sets the title flag.

  None of this happens on real hardware.

### 4.7 CarPlay "connected"
passat draws no video; it sends **282** (rectangle x, y, w, h as int32; `data[19]` = channel 3) and **284** (`3, 1/0` on/off) to zlink_demo, and the phone image would be a separate layer *under* the GL surface. Wherever the UI is transparent (alpha 0), the video shows through, which is why the EGL config needs alpha.

With `-e FAKE_CARPLAY=connected`:
- `start.sh` creates `/mnt/UDISK/carplay/{.btlicense,sc_db.db,.zj_info}`. Without these files passat shows the module-setup screen ("searching Bluetooth / Wi-Fi").
- the zlink stand-in plays the session sequence on hub 287: `03 01 01` → name `03 00 <name>` → `03 01 03` → `03 01 04` → `03 01 05` (mirroring active, spinner hidden).
- Do not send `03 01 02`, because it opens the Wi-Fi setup.
- The saved mirroring type must not be 0xFF. Set it with `savedata.mjs mirror=0`.

### 4.8 Hub message layout (SysV queues, key = hub user ID)
| User | ID |
|---|---|
| passat | 128 |
| qxtrecorder | 129 |
| CAppMgr | 130 |
| MCU | 131 |
| gun MCU | 132 |
| zlink_demo | 140 |
| qxota | 141 |
| manager (where everyone sends) | 255 |

Message layout:
```
off 0  long mtype (1)
    8  u32 sender ID
   12  u32 destination
   16  u32 type
   20  u32 func
   24  u32 time
   28  flags
   78  u16 data length
   80  data (<= 256)
msgsz = 72 + length
```
passat registers with 310, 198× 309 (`u32 type, u32 func`), then 271 `"passat"`, 4× 235 and 144. `fakehw.so` and `qxshim.so` log every message to `msg.log`.

---

Files:

| Path | Contents |
|---|---|
| `docker/shim/eglshim.c` | EGL shim |
| `docker/shim/fakehw.c` | passat preload |
| `docker/shim/qxshim.c` | qxservice preload |
| `docker/stack/mcu.py`, `mcuctl.py`, `mcumap.json` | fake MCU, its client and the hub-type ↔ MCU-command map |
| `docker/stack/fakeapp.py`, `fakepassat.py` | stand-in apps and the test passat |
| `docker/stack/start.sh`, `killall.sh` | container start and the killall logger |
| `docker/debug/` | peek-based helpers |
| `tools/fwextract.mjs` | swu/ext4 extractor |
| `tools/rgba2png.mjs` | frame to PNG |
| `tools/savedata.mjs` | settings file editor |
| `live/server.mjs` | live console |

Shared by a fellow group member for personal research; no vendor files included.
