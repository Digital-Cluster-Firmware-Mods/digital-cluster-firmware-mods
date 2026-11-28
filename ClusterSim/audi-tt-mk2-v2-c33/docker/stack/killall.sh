#!/bin/sh
# Replacement for busybox killall (qxservice uses "killall -60 <app>" to restart/stop apps).
# Default: only log. Under QEMU passat answers the 270 heartbeat late, qxservice then "restarts" it with killall -60,
# which would kill the slow passat again and again (killall loop). KILLALL_REAL=1 -> really signal (pkill -<sig> -x <name>).
echo "$(date +%T) killall $*" >> /out/svc/killall.log
[ -n "$KILLALL_REAL" ] && { sig=${1#-}; shift; for n in "$@"; do pkill "-$sig" -x "$n"; done; }
exit 0
