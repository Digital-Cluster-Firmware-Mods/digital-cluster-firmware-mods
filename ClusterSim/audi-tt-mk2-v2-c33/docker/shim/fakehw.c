// LD_PRELOAD for passat: fakes the display hardware and adds two debug aids.
//   /dev/fb0          -> memfd (1920x720x32, double height); FBIOGET_VSCREENINFO / FBIOGET_FSCREENINFO answered.
//                        passat (get_screen_res) reads VSCREENINFO and only uses EGL_DEFAULT_DISPLAY for exactly 1920x720.
//   /dev/disp         -> /dev/null, every ioctl on it returns 0 (Allwinner display/backlight driver)
//   /dev/tty0, /dev/tty -> /dev/null
//   /dev/input/event* -> FIFO $FAKE_KEYS (default /tmp/keys), opened O_RDWR so it never blocks; EVIOCG* ioctls return 0.
//                        This is only the PVRShell debug keyboard. Real steering-wheel keys come via the MCU (hub 124).
//   FBIOPUT_VSCREENINFO / FBIOPAN_DISPLAY / FBIOBLANK -> 0
// Debug aids:
//   - SysV message queue trace (msgget/msgsnd/msgrcv) -> $SHIM_OUT/msg.log (one line per hub message)
//   - memory peek/poke thread: write "r <hexaddr> <len>" or "w <hexaddr> <hexbytes>" to /tmp/peek.cmd -> answer in /tmp/peek.out
//     (raw access inside passat - a wrong address crashes passat; always write the command file atomically, see debug/peek.py)
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <linux/fb.h>

static int fb_fd = -1, disp_fd = -1, key_fd = -1;
static int W = 1920, H = 720;

static int redirect(const char *p, int flags, int (*ro)(const char *, int, ...)) {
  if (!p) return -2;
  if (!strcmp(p, "/dev/fb0")) {
    if (fb_fd < 0) { fb_fd = memfd_create("fb0", 0); ftruncate(fb_fd, (off_t)W * H * 4 * 2); fprintf(stderr, "[fakehw] /dev/fb0 faked (fd %d)\n", fb_fd); }
    return dup(fb_fd);
  }
  if (!strcmp(p, "/dev/disp")) { int fd = ro("/dev/null", O_RDWR); disp_fd = fd; fprintf(stderr, "[fakehw] /dev/disp faked (fd %d)\n", fd); return fd; }
  if (!strcmp(p, "/dev/tty0") || !strcmp(p, "/dev/tty")) return ro("/dev/null", O_RDWR);
  if (!strncmp(p, "/dev/input/event", 16)) {
    const char *fifo = getenv("FAKE_KEYS"); if (!fifo) fifo = "/tmp/keys";
    int fd = ro(fifo, O_RDWR | (flags & O_NONBLOCK));  // O_RDWR: does not block without a writer
    key_fd = fd; fprintf(stderr, "[fakehw] %s -> %s (fd %d)\n", p, fifo, fd); return fd;
  }
  return -2;
}
#define OPEN_IMPL(name) \
  int name(const char *p, int flags, ...) { \
    static int (*real)(const char *, int, ...); if (!real) real = dlsym(RTLD_NEXT, #name); \
    int r = redirect(p, flags, real); if (r != -2) return r; \
    va_list ap; va_start(ap, flags); mode_t m = (flags & O_CREAT) ? va_arg(ap, int) : 0; va_end(ap); \
    return real(p, flags, m); }
OPEN_IMPL(open)
OPEN_IMPL(open64)
int openat(int dirfd, const char *p, int flags, ...) {
  static int (*real)(int, const char *, int, ...); if (!real) real = dlsym(RTLD_NEXT, "openat");
  static int (*ro)(const char *, int, ...); if (!ro) ro = dlsym(RTLD_NEXT, "open");
  int r = redirect(p, flags, ro); if (r != -2) return r;
  va_list ap; va_start(ap, flags); mode_t m = (flags & O_CREAT) ? va_arg(ap, int) : 0; va_end(ap);
  return real(dirfd, p, flags, m);
}
int ioctl(int fd, unsigned long req, ...) {
  static int (*real)(int, unsigned long, ...); if (!real) real = dlsym(RTLD_NEXT, "ioctl");
  va_list ap; va_start(ap, req); void *arg = va_arg(ap, void *); va_end(ap);
  if (req == FBIOGET_VSCREENINFO && arg) {
    struct fb_var_screeninfo *v = arg; memset(v, 0, sizeof *v);
    v->xres = W; v->yres = H; v->xres_virtual = W; v->yres_virtual = H * 2; v->bits_per_pixel = 32;
    v->red.offset = 16; v->red.length = 8; v->green.offset = 8; v->green.length = 8; v->blue.length = 8; v->transp.offset = 24; v->transp.length = 8;
    v->width = 292; v->height = 110; v->pixclock = 10000;
    return 0;
  }
  if (req == FBIOGET_FSCREENINFO && arg) {
    struct fb_fix_screeninfo *f = arg; memset(f, 0, sizeof *f); strcpy(f->id, "fakefb"); f->smem_len = W * H * 4 * 2; f->line_length = W * 4; f->visual = FB_VISUAL_TRUECOLOR; return 0;
  }
  if (fd == disp_fd || req == FBIOPUT_VSCREENINFO || req == FBIOPAN_DISPLAY || req == FBIOBLANK) return 0;
  int r = real(fd, req, arg);
  if (r < 0 && (fd == key_fd)) return 0;  // EVIOCG* queries on the FIFO: pretend success
  return r;
}

// ---- trace of the SysV message queues (QX hub) ----
#include <sys/msg.h>
#include <stdint.h>
static FILE *mlog(void) { static FILE *f; if (!f) { const char *o = getenv("SHIM_OUT"); char p[256]; snprintf(p, sizeof p, "%s/msg.log", o ? o : "/out"); f = fopen(p, "a"); if (f) setvbuf(f, NULL, _IOLBF, 0); } return f; }
static void dumpmsg(const char *dir, int id, const void *p, size_t sz) {
  FILE *f = mlog(); if (!f || !p) return;
  const uint8_t *b = p; const uint32_t *u = (const uint32_t *)(b + 8);
  uint16_t dl = *(const uint16_t *)(b + 78);
  fprintf(f, "%s q=%d sz=%zu mtype=%ld src=%u w12=%u type=%u func=%u len=%u data=", dir, id, sz, *(const long *)b, u[0], u[1], u[2], u[3], dl);
  for (unsigned i = 0; i < dl && i < 64; i++) fprintf(f, "%02x", b[80 + i]);
  fprintf(f, "\n");
}
int msgget(key_t key, int flg) {
  static int (*real)(key_t, int); if (!real) real = dlsym(RTLD_NEXT, "msgget");
  int r = real(key, flg); FILE *f = mlog(); if (f) fprintf(f, "msgget key=%d (0x%x) flg=%o -> q=%d\n", key, key, flg, r); return r;
}
int msgsnd(int id, const void *p, size_t sz, int flg) {
  static int (*real)(int, const void *, size_t, int); if (!real) real = dlsym(RTLD_NEXT, "msgsnd");
  dumpmsg("SND", id, p, sz); return real(id, p, sz, flg);
}
ssize_t msgrcv(int id, void *p, size_t sz, long typ, int flg) {
  static ssize_t (*real)(int, void *, size_t, long, int); if (!real) real = dlsym(RTLD_NEXT, "msgrcv");
  ssize_t r = real(id, p, sz, typ, flg); if (r >= 0) dumpmsg("RCV", id, p, r); return r;
}

// ---- debug channel: /tmp/peek.cmd  "r <hexaddr> <len>" | "w <hexaddr> <hexbytes>"  -> answer in /tmp/peek.out
#include <pthread.h>
static void *peek_thread(void *arg) {
  (void)arg; char line[4096];
  for (;;) {
    usleep(200000);
    FILE *f = fopen("/tmp/peek.cmd", "r"); if (!f) continue;
    if (!fgets(line, sizeof line, f)) { fclose(f); unlink("/tmp/peek.cmd"); continue; }
    fclose(f); unlink("/tmp/peek.cmd");
    FILE *o = fopen("/tmp/peek.tmp", "w"); if (!o) continue;
    char op; unsigned long a = 0; char rest[4000] = "";
    if (sscanf(line, "%c %lx %3999s", &op, &a, rest) >= 2) {
      unsigned char *p = (unsigned char *)a;
      if (op == 'r') { int n = atoi(rest); if (n <= 0 || n > 65536) n = 64; for (int i = 0; i < n; i++) fprintf(o, "%02x%s", p[i], (i % 16 == 15) ? "\n" : " "); }
      else if (op == 'w') { for (int i = 0; rest[2 * i] && rest[2 * i + 1]; i++) { unsigned v; sscanf(rest + 2 * i, "%2x", &v); p[i] = (unsigned char)v; } fprintf(o, "ok\n"); }
    }
    fclose(o); rename("/tmp/peek.tmp", "/tmp/peek.out");
  }
  return 0;
}
__attribute__((constructor)) static void peek_init(void) { pthread_t t; pthread_create(&t, 0, peek_thread, 0); pthread_detach(t); }
