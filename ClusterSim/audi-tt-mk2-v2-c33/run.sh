#!/usr/bin/env bash
# Start the full stack.   ./run.sh [container-name]     (env: IMAGE, OUT_DIR, CPUS, plus anything in EXTRA_ARGS)
# Frames + logs land in $OUT_DIR (default ./out): frame.rgba/frame.txt, log.txt (passat), msg.log, svc/*.log
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
NAME="${1:-tt-v2-emu}"
IMAGE="${IMAGE:-tt-v2-emu}"
OUT_DIR="${OUT_DIR:-$HERE/out}"
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"
docker rm -f "$NAME" >/dev/null 2>&1 || true
# Fresh container each time (no stale /dev/shm semaphore, no stale SysV queues). Settings persist only if you mount
# /media/qxlog (db_data.bin), e.g. EXTRA_ARGS="-v $PWD/qxlog:/media/qxlog".
# shellcheck disable=SC2086
docker run -d --name "$NAME" --platform linux/arm64 \
  ${CPUS:+--cpus "$CPUS"} \
  -v "$OUT_DIR:/out" \
  -e TZ="${TZ:-UTC}" -e SHIM_EVERY="${SHIM_EVERY:-1}" \
  ${EXTRA_ARGS:-} \
  "$IMAGE"
echo "started $NAME; first frame usually after 1-3 min under QEMU:"
echo "  watch -n5 cat $OUT_DIR/frame.txt        # '<frame-no> 1920 720'"
echo "  node $HERE/tools/rgba2png.mjs $OUT_DIR/frame.rgba frame.png"
echo "  docker exec $NAME python3 /stack/mcuctl.py \"acc on; speed 80; rpm 2500\""
