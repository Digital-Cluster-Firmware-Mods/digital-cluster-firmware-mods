#!/bin/sh
# Full stack like in the car: MCU powers up -> (procd S30) qxlaunch -w -> launch.sh -> qxservice -> apps from <app_carplay>
#   passat (real, started by qxservice; qxshim.so injects the emulation environment), zlink_demo/qxtrecorder/qxota (stand-ins)
mkdir -p /out/svc /media/qxlog/log /mnt/UDISK/update/ota/ota /mnt/exUDISK /mnt/test
[ -p /tmp/keys ] || mkfifo /tmp/keys
# passat wraps its EGL init in sem_open("/sem_drm_sync") + sem_wait. A run that died inside that window leaves the
# semaphore at 0 (e.g. after "docker restart" if /dev/shm survived) -> next passat blocks forever before frame 1.
rm -f /dev/shm/sem.sem_drm_sync
if [ ! -f /media/qxlog/db_data.bin ] && [ -n "$DB_INIT" ] && [ -f "$DB_INIT" ]; then cp "$DB_INIT" /media/qxlog/db_data.bin; fi
echo "$(date +%T) start full stack (TEST_FAKEPASSAT=${TEST_FAKEPASSAT:-})" >> /out/svc/apps.log
# Pretend the CarPlay module is "paired + connected": -e FAKE_CARPLAY=connected or file /stack/fake_carplay.
# Otherwise passat (CMirrorView::on_init) shows the setup window (Wi-Fi / "searching Bluetooth") in the mirror view.
[ -z "$FAKE_CARPLAY" ] && [ -f /stack/fake_carplay ] && FAKE_CARPLAY=$(cat /stack/fake_carplay)
export FAKE_CARPLAY
if [ "$FAKE_CARPLAY" = "connected" ]; then
  mkdir -p /mnt/UDISK/carplay && touch /mnt/UDISK/carplay/.btlicense /mnt/UDISK/carplay/sc_db.db /mnt/UDISK/carplay/.zj_info
  echo "$(date +%T) FAKE_CARPLAY=connected: created /mnt/UDISK/carplay/{.btlicense,sc_db.db,.zj_info}" >> /out/svc/apps.log
fi
# 1. the MCU runs before the CPU in the car
env -u LD_PRELOAD python3 /stack/mcu.py >> /out/svc/mcu.out 2>&1 &
until [ -e /dev/ttyS3 ]; do sleep 0.2; done
# 2. boot chain (procd environment: cwd /, output = console). stdbuf keeps the console log line-buffered.
cd /
LIBSTDBUF=$(ls /usr/libexec/coreutils/libstdbuf.so 2>/dev/null)
LD_LIBRARY_PATH=/opt/qxlibs:/shim LD_PRELOAD="/stack/qxshim.so $LIBSTDBUF" _STDBUF_O=L _STDBUF_E=L \
  /usr/qx/qxlaunch/qxlaunch -w >> /out/svc/console.txt 2>&1
# 3. stay alive; docker stop -> stop qxservice cleanly (SYS_DISCONN to the MCU, killall of the apps)
stop() { echo "$(date +%T) stop" >> /out/svc/apps.log; pkill -INT -x qxservice; sleep 4; pkill -x passat; pkill -f fakeapp.py; pkill -f fakepassat.py; exit 0; }
trap stop TERM INT
sleep 3
while pgrep -x qxservice >/dev/null; do sleep 2 & wait $!; done
echo "$(date +%T) qxservice exited" >> /out/svc/apps.log
