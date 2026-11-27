# TT cluster simulator

Runs the Audi TT digital cluster UI (`passat`, from the cluster's own firmware) on a normal PC, in a
window, so you can preview mods: boot and dash logos, language/text edits, XML tweaks. You can drive
the menus with the keyboard and set the gauges (rpm, speed, coolant, fuel, gear, clock, mileage and
outside temperature).

It runs the real arm64 `passat` binary under `qemu-aarch64-static` (user mode, no root needed), with
Mesa's software OpenGL ES in place of the cluster's PowerVR GPU. A small preload shim
(`clustershim.so`) bridges the gaps. **No firmware is included.** You supply your own; this package is
only the tooling.

> **⚠ Tested only with the Audi TT v1 cluster firmware.**
> The V2 (C33) cluster firmware has **not** been tested. It may lay out its files differently or need
> other changes, so it may not work. If you have a V2, please test it and report back. Setup tells you
> if it can't find the `passat` binary where it expects it.

---

## Requirements

- An x86-64 PC running Linux, or Windows 10/11 with **WSL2 + Ubuntu**. On Windows 11, WSLg shows
  the window. On Windows 10 you need an X server such as VcXsrv.
- Packages (Ubuntu/Debian/WSL):
  ```
  sudo apt install qemu-user-static python3 python3-tk dpkg e2fsprogs
  ```
- An internet connection for the one-time setup (it downloads about 100 MB).
- About 0.5 GB of disk space.

## Setup (once)

1. **Extract this package** somewhere in your Linux home folder, e.g. `~/tt-cluster-sim`.
   On WSL, keep it in the Linux filesystem (`~/...`), not under `/mnt/c`. That's much faster,
   and file permissions work properly there.

2. **Get the rootfs from your firmware.** Extract the `rootfs.img` from your (decrypted) cluster OTA
   update file. Then either:
   - put `rootfs.img` (or `rootfs.img.gz`) in the package folder, or
   - extract the image yourself and put its contents in `firmware/`, so that
     `firmware/usr/qx/passat/passat` exists.

   Only `usr/qx` (the cluster app and its Assets) is used.

3. **Run setup:**
   ```
   cd ~/tt-cluster-sim
   ./setup.sh
   ```
   This builds `base/`. It downloads Ubuntu Base 24.04 arm64 and the Mesa graphics packages from
   Ubuntu's servers, then copies `usr/qx` out of your firmware. No sudo is needed. It takes under a minute.
   - The firmware can be elsewhere: `./setup.sh /path/to/rootfs.img` or `./setup.sh /path/to/extracted-rootfs`.
   - To try a different firmware later: `./setup.sh --firmware-only /path/to/other/rootfs.img`.
   - To rebuild from scratch: `rm -rf base` then `./setup.sh`.

## Run

```
./cluster-live.sh
```

A 1920×720 window opens showing the cluster. It runs at a few frames per second, which is expected
for software rendering of an emulated CPU. To quit, press **Esc** or close the window. To restart
the cluster, press **F5** or click the *Restart cluster* button (use this after changing mods).

### Controls

| Key | Action |
|---|---|
| ↑ / ↓ | steering wheel up / down (short press) |
| ← / → | move along the top tab bar (like holding up/down on the wheel) |
| Enter | OK |
| Backspace | return |
| L | long-press OK |
| Shift+↑ / Shift+↓ | long-press up / down |
| R / S / T / F | set rpm / speed / coolant temp / fuel level (prompts for a value) |
| G | set gear (1–7, N, R; P/D/S for automatics) |
| O | set outside temperature |
| M | set mileage (trip is calculated from it, starting at 0.0) |
| K | set the clock (hh:mm, or `now`) |
| D | re-apply the startup defaults |
| 0 | toggle ignition (off = the cluster runs its shutdown sequence) |
| F5 | restart the cluster |
| Esc | quit |

Speed and mileage are in miles by default. Add `k` for metric (e.g. `100k`). Leave a prompt
empty to stop sending that value.

### Startup values: `cluster-defaults.ini`

This is created on first run. It sets the mileage, outside temperature, fuel, clock, gear and
coolant applied at startup. Edit it freely; comment a line out with `#` to leave that value unset.

## Mods: `rootfs_overlay/`

Any file you put in `rootfs_overlay/` replaces the file at the **same path** in the firmware, like the
cluster's own rootfs overlay. Some examples:

```
rootfs_overlay/usr/qx/passat/Assets/logo/12.zip                       boot logo
rootfs_overlay/usr/qx/passat/Assets/dashboard/default_pannel_logo.zip dash logo
rootfs_overlay/usr/qx/passat/Assets/language/en.xml                   English text
```

- You can also extract a backup of your cluster's `rootfs_data` partition into `rootfs_overlay/`.
  If `rootfs_overlay/upper/` exists, the simulator uses that, since it's where the overlay's
  real changes live.
- Changes are picked up when the cluster (re)starts, so press F5. About 30 seconds after a
  start, the terminal lists which overlay files were actually used.
- Only individual files are replaced; you can't add new folders to a directory listing.
  The original files to start from are in `base/usr/qx/passat/Assets/`.

## Saved settings: `db_data.bin`

The cluster keeps its settings (dash layout, colours, units, display options and so on) in
`/media/qxlog/db_data.bin`. **A generic one is included** and setup puts it in `base/`. The running
copy is `run/qxlog/db_data.bin`, which changes as you use the menus.

**To use your own cluster's settings:** SSH into the cluster as root and copy the file off, e.g.
```
scp root@<cluster-ip>:/media/qxlog/db_data.bin .
```
Then put it at `rootfs_overlay/media/qxlog/db_data.bin` (or
`rootfs_overlay/upper/media/qxlog/db_data.bin` if you use an `upper/` folder) and delete
`run/qxlog/db_data.bin`. The next start picks it up and shows which file it used.

To reset to the original settings at any time, delete `run/qxlog/db_data.bin`.

## Troubleshooting

- **Nothing in the window / black:** wait. The boot animation takes a while at this speed. Check
  `run/live.log` for errors.
- **Too slow:** `RENDER_EVERY=6 ./cluster-live.sh` skips more frames (the default is 4). The app
  logic still runs every frame.
- **The terminal stops showing what you type after quitting:** type `stty sane` and press Enter.
  The launcher normally restores it.
- **The line `ld.so: object ... clustershim.so ... cannot be preloaded` in the log** is harmless. It
  comes from a helper command passat runs in the background.
- **The window doesn't appear (WSL on Windows 10):** start an X server and set `DISPLAY`.

## Files

| File | What it is |
|---|---|
| `setup.sh` | one-time setup; builds `base/` |
| `cluster-live.sh` | starts the cluster and the viewer window |
| `viewer.py` | the window: keys, gauges and ignition, talking to `passat` over its message queues |
| `clustershim.c` / `clustershim.so` | the LD_PRELOAD shim (source + prebuilt arm64 build) |
| `db_data.bin` | generic saved settings |
| `firmware/` | optional: your extracted firmware rootfs |
| `rootfs_overlay/` | your mods |
| `base/` | created by setup: Ubuntu arm64 + Mesa + your firmware's `usr/qx` |
| `run/` | created at runtime: logs, the live frame and the working settings copy |

To rebuild the shim (optional; needs `sudo apt install gcc-aarch64-linux-gnu`):
```
aarch64-linux-gnu-gcc -O2 -Wall -shared -fPIC -Wl,-z,relro,-z,now -o clustershim.so clustershim.c -ldl
```
