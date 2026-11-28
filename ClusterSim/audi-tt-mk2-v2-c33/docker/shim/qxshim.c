// LD_PRELOAD for qxservice ONLY (full-stack emulation):
//  - system("/usr/qx/passat/passat &") -> starts the REAL passat at its original path (comm "passat"; it finds its Assets
//    via /proc/self/exe) but with the emulation environment (LD_LIBRARY_PATH=/shim, LD_PRELOAD=/shim/fakehw.so,
//    -width/-height, cwd, log) and only if no passat is running yet (qxservice restarts apps after "killall -60";
//    a second passat under QEMU would eat all CPU).
//    Before each start the POSIX semaphore /dev/shm/sem.sem_drm_sync is removed: passat wraps its EGL init in
//    sem_open("/sem_drm_sync", O_CREAT, 0644, 1) + sem_wait; a passat that died inside that window leaves the
//    semaphore at 0 and every later start blocks forever before the first frame.
//  - /dev/disp -> /dev/null (backlight ioctl returns 0)
//  - trace msgget/msgsnd/msgrcv -> $QXSHIM_OUT/msg.log (default /out/svc), one line per message (QXSHIM_QUIET=1 disables)
//  - NO peek thread (that belongs to passat/fakehw.so, otherwise the wrong process answers /tmp/peek.cmd)
// Env: PASSAT_ARGS (default "-width=1920 -height=720"), PASSAT_LOG (default /out/log.txt), TEST_FAKEPASSAT=1 (start a
//      Python stand-in instead of passat - not shipped in this package).
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/msg.h>

static int disp_fd = -1;

static int redirect(const char *p, int (*ro)(const char *, int, ...)) {
  if (p && !strcmp(p, "/dev/disp")) { disp_fd = ro("/dev/null", O_RDWR); return disp_fd; }
  return -2;
}
#define OPEN_IMPL(name) \
  int name(const char *p, int flags, ...) { \
    static int (*real)(const char *, int, ...); if (!real) real = dlsym(RTLD_NEXT, #name); \
    int r = redirect(p, real); if (r != -2) return r; \
    va_list ap; va_start(ap, flags); mode_t m = (flags & O_CREAT) ? va_arg(ap, int) : 0; va_end(ap); \
    return real(p, flags, m); }
OPEN_IMPL(open)
OPEN_IMPL(open64)
int ioctl(int fd, unsigned long req, ...) {
  static int (*real)(int, unsigned long, ...); if (!real) real = dlsym(RTLD_NEXT, "ioctl");
  va_list ap; va_start(ap, req); void *arg = va_arg(ap, void *); va_end(ap);
  if (fd >= 0 && fd == disp_fd) return 0;
  return real(fd, req, arg);
}

// ---- redirect the passat start ----
int system(const char *cmd) {
  static int (*real)(const char *); if (!real) real = dlsym(RTLD_NEXT, "system");
  char buf[2048];
  if (cmd && strstr(cmd, "/usr/qx/passat/passat")) {
    const char *test = getenv("TEST_FAKEPASSAT");
    if (test && *test) {
      snprintf(buf, sizeof buf, "env -u LD_PRELOAD python3 /stack/fakepassat.py >> /out/svc/fakepassat.out 2>&1 &");
    } else {
      const char *args = getenv("PASSAT_ARGS"); if (!args) args = "-width=1920 -height=720";
      const char *log = getenv("PASSAT_LOG"); if (!log) log = "/out/log.txt";
      snprintf(buf, sizeof buf,
               "if pgrep -x passat >/dev/null; then echo \"$(date +%%T) passat already running - no second start\" >> /out/svc/apps.log; "
               "else rm -f /dev/shm/sem.sem_drm_sync; "
               "cd /usr/qx/passat && env LD_LIBRARY_PATH=/shim LD_PRELOAD=/shim/fakehw.so SHIM_OUT=/out ./passat %s >> %s 2>&1 & "
               "echo \"$(date +%%T) passat started\" >> /out/svc/apps.log; fi", args, log);
    }
    cmd = buf;
  }
  FILE *f = fopen("/out/svc/system.log", "a"); if (f) { fprintf(f, "%ld system(%s)\n", (long)time(NULL), cmd ? cmd : "(null)"); fclose(f); }
  return real(cmd);
}

// ---- trace of the hub queues ----
static FILE *mlog(void) {
  static FILE *f;
  if (!f) { const char *o = getenv("QXSHIM_OUT"); char p[256]; snprintf(p, sizeof p, "%s/msg.log", o ? o : "/out/svc"); f = fopen(p, "a"); }
  return f;
}
static void dumpmsg(const char *dir, int id, const void *p, size_t sz) {
  FILE *f = mlog(); if (!f || !p) return;
  const uint8_t *b = p; const uint32_t *u = (const uint32_t *)(b + 8);
  uint16_t dl = *(const uint16_t *)(b + 78);
  struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
  char line[1400];
  int n = snprintf(line, sizeof line, "%ld.%03ld %s q=%d src=%u dst=%u type=%u func=%u len=%u flags=%02x%02x%02x%02x data=",
                   (long)ts.tv_sec, ts.tv_nsec / 1000000, dir, id, u[0], u[1], u[2], u[3], dl, b[28], b[29], b[30], b[31]);
  for (unsigned i = 0; i < dl && i < 256 && 72 + i < sz + 8 && n < (int)sizeof line - 4; i++) n += snprintf(line + n, sizeof line - n, "%02x", b[80 + i]);
  line[n++] = '\n'; fwrite(line, 1, n, f); fflush(f);
}
int msgget(key_t key, int flg) {
  static int (*real)(key_t, int); if (!real) real = dlsym(RTLD_NEXT, "msgget");
  int r = real(key, flg); FILE *f = mlog(); if (f) { fprintf(f, "msgget key=%d -> q=%d\n", key, r); fflush(f); } return r;
}
int msgsnd(int id, const void *p, size_t sz, int flg) {
  static int (*real)(int, const void *, size_t, int); if (!real) real = dlsym(RTLD_NEXT, "msgsnd");
  if (!getenv("QXSHIM_QUIET")) dumpmsg("SND", id, p, sz);
  return real(id, p, sz, flg);
}
ssize_t msgrcv(int id, void *p, size_t sz, long typ, int flg) {
  static ssize_t (*real)(int, void *, size_t, long, int); if (!real) real = dlsym(RTLD_NEXT, "msgrcv");
  ssize_t r = real(id, p, sz, typ, flg); if (r >= 0 && !getenv("QXSHIM_QUIET")) dumpmsg("RCV", id, p, r); return r;
}
