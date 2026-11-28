# syntax=docker/dockerfile:1
# Full-stack emulation of the V2/C33 cluster software: real qxservice + real passat + fake MCU + stand-in apps, ONE container
# (all processes must share the SysV IPC namespace = the "QX hub" message queues).
#
# The firmware is NOT part of this build context. build.sh passes it in as named build contexts (BuildKit):
#   qx     = <your rootfs>/usr/qx              (passat, qxservice, qxlaunch, qxtrecorder, qxota, Assets ...)
#   qxlibs = the 9 rootfs libraries qxservice needs (staged by build.sh, symlinks resolved)
# Manual equivalent:
#   docker build --platform linux/arm64 --build-context qx=$FIRMWARE_ROOT/usr/qx --build-context qxlibs=<dir> -t tt-v2-emu docker/
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      libegl1 libgles2 libegl-mesa0 libgl1-mesa-dri libbz2-1.0 zlib1g \
      gcc libc6-dev libegl-dev libgles-dev procps python3 tzdata strace \
    && rm -rf /var/lib/apt/lists/*

# --- our shims ---
COPY shim/ /shim/
RUN mkdir -p /stack \
 && gcc -shared -fPIC -O2 -o /shim/libEGL.so /shim/eglshim.c -ldl \
 && gcc -shared -fPIC -O2 -o /shim/fakehw.so /shim/fakehw.c -ldl -lpthread \
 && gcc -shared -fPIC -O2 -o /stack/qxshim.so /shim/qxshim.c -ldl \
 && ln -sf /usr/lib/aarch64-linux-gnu/libGLESv2.so.2 /shim/libGLESv2.so

# --- your firmware (named build contexts, see header) ---
COPY --from=qx . /usr/qx
COPY --from=qxlibs . /opt/qxlibs

# --- fake MCU, stand-in apps, debug helpers ---
COPY stack/ /stack/
COPY debug/ /stack/
RUN install -m 755 /stack/killall.sh /usr/bin/killall \
 && mv /usr/qx/qxtrecorder/qxtrecorder /usr/qx/qxtrecorder/qxtrecorder.orig \
 && mv /usr/qx/qxota/qxota /usr/qx/qxota/qxota.orig \
 && printf '#!/bin/sh\nexec env -u LD_PRELOAD python3 /stack/fakeapp.py 129 qxtrecorder >> /out/svc/fakeapp.out 2>&1\n' > /usr/qx/qxtrecorder/qxtrecorder \
 && printf '#!/bin/sh\nexec env -u LD_PRELOAD python3 /stack/fakeapp.py 141 qxota >> /out/svc/fakeapp.out 2>&1\n' > /usr/qx/qxota/qxota \
 && printf '#!/bin/sh\nexec env -u LD_PRELOAD python3 /stack/fakeapp.py 140 zlink_demo >> /out/svc/fakeapp.out 2>&1\n' > /usr/bin/zlink_demo \
 && chmod 755 /usr/qx/qxtrecorder/qxtrecorder /usr/qx/qxota/qxota /usr/bin/zlink_demo \
      /usr/qx/qxlaunch/qxlaunch /usr/qx/qxservice/qxservice /usr/qx/passat/passat /stack/*.sh /stack/*.py \
 && find /usr/qx -name '*.sh' -exec chmod 755 {} + \
 && mkdir -p /out/svc /media/qxlog/log /mnt/UDISK/update/ota/ota /mnt/exUDISK /mnt/test

ENV LD_LIBRARY_PATH=/shim EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe SHIM_OUT=/out
EXPOSE 7300
WORKDIR /
CMD ["sh", "/stack/start.sh"]
