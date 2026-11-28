#!/usr/bin/env python3
"""Client for the fake MCU (mcu.py, TCP 127.0.0.1:7300). Commands separated by ';':
  python3 /stack/mcuctl.py "acc on; speed 120; rpm 3000; wheel down; sleep 1; wheel ok; time 10:30; coolant 90; fuel 30; temp 5; state"
'sleep <s>' runs in this client. Full list: python3 /stack/mcuctl.py help
Env MCU_HOST / MCU_PORT to reach it from outside the container (publish the port with -p 127.0.0.1:7300:7300)."""
import os, socket, sys, time
cmds = [c.strip() for c in " ".join(sys.argv[1:]).split(";") if c.strip()]
if not cmds:
    print(__doc__); sys.exit(0)
s = socket.create_connection((os.environ.get("MCU_HOST", "127.0.0.1"), int(os.environ.get("MCU_PORT", "7300"))), timeout=5)
f = s.makefile("rwb")
for c in cmds:
    if c.split()[0] == "sleep":
        time.sleep(float(c.split()[1])); continue
    f.write((c + "\n").encode()); f.flush()
    print(f"{c} -> {f.readline().decode().strip()}")
s.close()
