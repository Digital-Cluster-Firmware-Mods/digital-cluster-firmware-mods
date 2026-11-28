// libEGL.so replacement for passat (PVRShell "NullWS" on PowerVR in the car).
// passat dlopen()s "libEGL.so"; with LD_LIBRARY_PATH=/shim it gets this file, which forwards everything to Mesa
// (libEGL.so.1, llvmpipe) and changes only what cannot work without the real PowerVR/fbdev stack:
//   - eglGetDisplay(anything)       -> Mesa *surfaceless* platform display (no X/Wayland/GBM needed)
//   - eglChooseConfig               -> EGL_SURFACE_TYPE forced to PBUFFER_BIT, ALPHA_SIZE >= 8,
//                                      NATIVE_RENDERABLE / NATIVE_VISUAL_TYPE dropped (otherwise 0 configs)
//   - eglGetConfigAttrib(SURFACE_TYPE) reports WINDOW_BIT as well (PVRShell checks it)
//   - eglCreateWindowSurface(win=0) -> pbuffer W x H (default 1920x720)
//   - eglSwapBuffers                -> glReadPixels + write $SHIM_OUT/frame.rgba (top-down RGBA) and frame.txt ("<n> <w> <h>")
//   - eglSwapInterval / eglSurfaceAttrib always succeed
// Env: SHIM_W, SHIM_H (surface size), SHIM_OUT (/out), SHIM_EVERY (dump every Nth frame, 0 = never), SHIM_FRAME_MS (sleep per frame)
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>

static void *R;            // real libEGL (Mesa)
static int W = 1920, H = 720;
static unsigned long frame = 0;
#define REAL(name) static __typeof__(name) *real_##name; if (!real_##name) real_##name = dlsym(R, #name)
static void init(void) {
  if (R) return;
  R = dlopen("libEGL.so.1", RTLD_NOW | RTLD_GLOBAL);
  if (!R) { fprintf(stderr, "[shim] libEGL.so.1 missing: %s\n", dlerror()); exit(1); }
  if (getenv("SHIM_W")) W = atoi(getenv("SHIM_W"));
  if (getenv("SHIM_H")) H = atoi(getenv("SHIM_H"));
  fprintf(stderr, "[shim] EGL shim active, %dx%d\n", W, H);
}

EGLDisplay eglGetDisplay(EGLNativeDisplayType d) {
  init();
  PFNEGLGETPLATFORMDISPLAYEXTPROC gp = (PFNEGLGETPLATFORMDISPLAYEXTPROC)((void *(*)(const char *))dlsym(R, "eglGetProcAddress"))("eglGetPlatformDisplayEXT");
  EGLDisplay dpy = gp ? gp(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, NULL) : EGL_NO_DISPLAY;
  fprintf(stderr, "[shim] eglGetDisplay -> surfaceless %p\n", dpy);
  return dpy;
}
EGLBoolean eglChooseConfig(EGLDisplay dpy, const EGLint *attr, EGLConfig *cfg, EGLint n, EGLint *num) {
  init(); REAL(eglChooseConfig);
  EGLint a[128]; int i = 0, j = 0, hasST = 0, hasA = 0;
  if (attr) for (; attr[i] != EGL_NONE && j < 120; i += 2) {
    EGLint k = attr[i], v = attr[i + 1];
    if (k == EGL_SURFACE_TYPE) { v = EGL_PBUFFER_BIT; hasST = 1; }
    if (k == EGL_ALPHA_SIZE) { if (v < 8) v = 8; hasA = 1; }  // keep alpha: the video layer (CarPlay/HDMI) sits below the UI
    if (k == EGL_NATIVE_RENDERABLE || k == EGL_NATIVE_VISUAL_TYPE) continue;
    a[j++] = k; a[j++] = v;
  }
  if (!hasST) { a[j++] = EGL_SURFACE_TYPE; a[j++] = EGL_PBUFFER_BIT; }
  if (!hasA) { a[j++] = EGL_ALPHA_SIZE; a[j++] = 8; }
  a[j] = EGL_NONE;
  EGLBoolean r = real_eglChooseConfig(dpy, a, cfg, n, num);
  fprintf(stderr, "[shim] eglChooseConfig -> %d (%d configs)\n", r, num ? *num : -1);
  return r;
}
EGLSurface eglCreateWindowSurface(EGLDisplay dpy, EGLConfig cfg, EGLNativeWindowType win, const EGLint *attr) {
  init(); REAL(eglCreatePbufferSurface);
  const EGLint pa[] = { EGL_WIDTH, W, EGL_HEIGHT, H, EGL_NONE };
  EGLSurface s = real_eglCreatePbufferSurface(dpy, cfg, pa);
  fprintf(stderr, "[shim] eglCreateWindowSurface -> pbuffer %dx%d %p\n", W, H, s);
  return s;
}
static void dump(void) {
  const char *out = getenv("SHIM_OUT"); if (!out) out = "/out";
  int every = getenv("SHIM_EVERY") ? atoi(getenv("SHIM_EVERY")) : 1;
  if (every <= 0 || frame % every) return;
  static void (*rp)(GLint, GLint, GLsizei, GLsizei, GLenum, GLenum, void *);
  if (!rp) rp = (void *)((void *(*)(const char *))dlsym(R, "eglGetProcAddress"))("glReadPixels");
  static uint8_t *buf; if (!buf) buf = malloc((size_t)W * H * 4);
  rp(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, buf);
  char tmp[512], fin[512];
  snprintf(tmp, sizeof tmp, "%s/.frame.tmp", out); snprintf(fin, sizeof fin, "%s/frame.rgba", out);
  FILE *f = fopen(tmp, "wb"); if (!f) return;
  // GL returns bottom row first -> flip
  for (int y = H - 1; y >= 0; y--) fwrite(buf + (size_t)y * W * 4, 1, (size_t)W * 4, f);
  fclose(f); rename(tmp, fin);
  snprintf(tmp, sizeof tmp, "%s/frame.txt", out); f = fopen(tmp, "w"); if (f) { fprintf(f, "%lu %d %d\n", frame, W, H); fclose(f); }
}
EGLBoolean eglSwapBuffers(EGLDisplay dpy, EGLSurface s) {
  init(); REAL(eglSwapBuffers);
  frame++; dump();
  if (frame < 4 || frame % 100 == 0) fprintf(stderr, "[shim] frame %lu\n", frame);
  int ms = getenv("SHIM_FRAME_MS") ? atoi(getenv("SHIM_FRAME_MS")) : 0; if (ms) usleep(ms * 1000);
  return real_eglSwapBuffers(dpy, s);
}

// Everything else is passed through to Mesa 1:1
#define FWD0(ret, name) ret name(void) { init(); REAL(name); return real_##name(); }
FWD0(EGLint, eglGetError)
FWD0(EGLBoolean, eglReleaseThread)
FWD0(EGLDisplay, eglGetCurrentDisplay)
FWD0(EGLContext, eglGetCurrentContext)
FWD0(EGLenum, eglQueryAPI)
FWD0(EGLBoolean, eglWaitClient)
FWD0(EGLBoolean, eglWaitGL)
EGLBoolean eglInitialize(EGLDisplay d, EGLint *a, EGLint *b) { init(); REAL(eglInitialize); EGLBoolean r = real_eglInitialize(d, a, b); fprintf(stderr, "[shim] eglInitialize -> %d (EGL %d.%d)\n", r, a ? *a : 0, b ? *b : 0); return r; }
EGLBoolean eglTerminate(EGLDisplay d) { init(); REAL(eglTerminate); return real_eglTerminate(d); }
const char *eglQueryString(EGLDisplay d, EGLint n) { init(); REAL(eglQueryString); return real_eglQueryString(d, n); }
EGLBoolean eglGetConfigs(EGLDisplay d, EGLConfig *c, EGLint n, EGLint *num) { init(); REAL(eglGetConfigs); return real_eglGetConfigs(d, c, n, num); }
EGLBoolean eglGetConfigAttrib(EGLDisplay d, EGLConfig c, EGLint a, EGLint *v) { init(); REAL(eglGetConfigAttrib); EGLBoolean r = real_eglGetConfigAttrib(d, c, a, v); if (a == EGL_SURFACE_TYPE && v) *v |= EGL_WINDOW_BIT; return r; }
EGLSurface eglCreatePbufferSurface(EGLDisplay d, EGLConfig c, const EGLint *a) { init(); REAL(eglCreatePbufferSurface); return real_eglCreatePbufferSurface(d, c, a); }
EGLSurface eglCreatePixmapSurface(EGLDisplay d, EGLConfig c, EGLNativePixmapType p, const EGLint *a) { init(); REAL(eglCreatePbufferSurface); const EGLint pa[] = { EGL_WIDTH, 16, EGL_HEIGHT, 16, EGL_NONE }; return real_eglCreatePbufferSurface(d, c, pa); }
EGLBoolean eglDestroySurface(EGLDisplay d, EGLSurface s) { init(); REAL(eglDestroySurface); return real_eglDestroySurface(d, s); }
EGLBoolean eglQuerySurface(EGLDisplay d, EGLSurface s, EGLint a, EGLint *v) { init(); REAL(eglQuerySurface); return real_eglQuerySurface(d, s, a, v); }
EGLBoolean eglBindAPI(EGLenum api) { init(); REAL(eglBindAPI); return real_eglBindAPI(api); }
EGLSurface eglCreatePbufferFromClientBuffer(EGLDisplay d, EGLenum t, EGLClientBuffer b, EGLConfig c, const EGLint *a) { init(); REAL(eglCreatePbufferFromClientBuffer); return real_eglCreatePbufferFromClientBuffer(d, t, b, c, a); }
EGLBoolean eglSurfaceAttrib(EGLDisplay d, EGLSurface s, EGLint a, EGLint v) { init(); REAL(eglSurfaceAttrib); real_eglSurfaceAttrib(d, s, a, v); return EGL_TRUE; }
EGLBoolean eglBindTexImage(EGLDisplay d, EGLSurface s, EGLint b) { init(); REAL(eglBindTexImage); return real_eglBindTexImage(d, s, b); }
EGLBoolean eglReleaseTexImage(EGLDisplay d, EGLSurface s, EGLint b) { init(); REAL(eglReleaseTexImage); return real_eglReleaseTexImage(d, s, b); }
EGLBoolean eglSwapInterval(EGLDisplay d, EGLint i) { init(); REAL(eglSwapInterval); real_eglSwapInterval(d, i); return EGL_TRUE; }
EGLContext eglCreateContext(EGLDisplay d, EGLConfig c, EGLContext s, const EGLint *a) { init(); REAL(eglCreateContext); EGLContext r = real_eglCreateContext(d, c, s, a); fprintf(stderr, "[shim] eglCreateContext -> %p\n", r); return r; }
EGLBoolean eglDestroyContext(EGLDisplay d, EGLContext c) { init(); REAL(eglDestroyContext); return real_eglDestroyContext(d, c); }
EGLBoolean eglMakeCurrent(EGLDisplay d, EGLSurface a, EGLSurface b, EGLContext c) { init(); REAL(eglMakeCurrent); EGLBoolean r = real_eglMakeCurrent(d, a, b, c); static int once; if (!once++) fprintf(stderr, "[shim] eglMakeCurrent -> %d\n", r); return r; }
EGLSurface eglGetCurrentSurface(EGLint w) { init(); REAL(eglGetCurrentSurface); return real_eglGetCurrentSurface(w); }
EGLBoolean eglQueryContext(EGLDisplay d, EGLContext c, EGLint a, EGLint *v) { init(); REAL(eglQueryContext); return real_eglQueryContext(d, c, a, v); }
EGLBoolean eglWaitNative(EGLint e) { init(); REAL(eglWaitNative); return real_eglWaitNative(e); }
EGLBoolean eglCopyBuffers(EGLDisplay d, EGLSurface s, EGLNativePixmapType t) { return EGL_TRUE; }
__eglMustCastToProperFunctionPointerType eglGetProcAddress(const char *n) { init(); REAL(eglGetProcAddress); return real_eglGetProcAddress(n); }
