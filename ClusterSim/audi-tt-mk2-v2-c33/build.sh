#!/usr/bin/env bash
# Build the emulator image from YOUR OWN decrypted V2/C33 rootfs.
#   FIRMWARE_ROOT=/path/to/rootfs ./build.sh [image-name]
# FIRMWARE_ROOT = a directory that contains usr/qx/... and usr/lib/... of the rootfs, e.g.
#   - a loop mount:            sudo mount -o loop,ro rootfs.ext4 /mnt/ttfw          -> FIRMWARE_ROOT=/mnt/ttfw
#   - our extractor's output:  node tools/fwextract.mjs extract rootfs.ext4 ./fw    -> FIRMWARE_ROOT=./fw
#   - 7-Zip / debugfs output with the same layout
# Nothing from the firmware is copied into this folder; it is passed to Docker as named build contexts.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
IMAGE="${1:-${IMAGE:-tt-v2-emu}}"
: "${FIRMWARE_ROOT:?set FIRMWARE_ROOT to your extracted/mounted rootfs (directory containing usr/qx)}"
FIRMWARE_ROOT="$(cd "$FIRMWARE_ROOT" && pwd)"
for f in usr/qx/passat/passat usr/qx/qxservice/qxservice usr/qx/qxservice/qxservice.xml usr/qx/qxlaunch/qxlaunch usr/qx/qxlaunch/launch.sh \
         usr/qx/qxtrecorder/qxtrecorder usr/qx/qxota/qxota; do
  [ -e "$FIRMWARE_ROOT/$f" ] || { echo "missing: $FIRMWARE_ROOT/$f" >&2; exit 1; }
done

# Stage the libraries qxservice needs (no matching sonames in Debian bookworm). Symlinks are resolved INSIDE the
# firmware tree (absolute links like /usr/lib/x -> $FIRMWARE_ROOT/usr/lib/x), so a loop-mounted rootfs works too.
LIBS="libasound.so.2 libffi.so.6 libgio-2.0.so.0 libglib-2.0.so.0 libgmodule-2.0.so.0 libgobject-2.0.so.0 libjson-c.so.4 libpcre.so.1 libsbc.so.1"
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/ttlibs.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
resolve() {   # $1 = path inside the rootfs (absolute)
  local p="$1" n=0 t
  while [ -L "$FIRMWARE_ROOT$p" ] && [ $n -lt 20 ]; do
    t="$(readlink "$FIRMWARE_ROOT$p")"
    case "$t" in /*) p="$t" ;; *) p="$(dirname "$p")/$t" ;; esac
    n=$((n + 1))
  done
  echo "$FIRMWARE_ROOT$p"
}
for l in $LIBS; do
  src=""
  for d in /usr/lib /lib; do r="$(resolve "$d/$l")"; [ -f "$r" ] && { src="$r"; break; }; done
  [ -n "$src" ] || { echo "missing library in rootfs: $l (looked in /usr/lib and /lib)" >&2; exit 1; }
  cp "$src" "$STAGE/$l"
done
echo "firmware: $FIRMWARE_ROOT"
command -v sha256sum >/dev/null && sha256sum "$FIRMWARE_ROOT/usr/qx/passat/passat" "$FIRMWARE_ROOT/usr/qx/qxservice/qxservice" || true

docker build --platform linux/arm64 \
  --build-context qx="$FIRMWARE_ROOT/usr/qx" \
  --build-context qxlibs="$STAGE" \
  -t "$IMAGE" "$HERE/docker"
echo "built image $IMAGE"
