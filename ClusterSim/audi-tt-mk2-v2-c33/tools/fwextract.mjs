#!/usr/bin/env node
// Read-only helpers for YOUR OWN decrypted V2/C33 firmware (no external dependencies, Node >= 18).
//
//   node fwextract.mjs swu     <update.swu> <out-dir>            extract the 'rootfs' image (ext4) from the SWUpdate cpio
//   node fwextract.mjs ls      <rootfs.ext4> <path>               list a directory inside the ext4 image
//   node fwextract.mjs extract <rootfs.ext4> <out-dir>            extract what the emulator needs:
//                                                                  <out-dir>/usr/qx/...  and  <out-dir>/usr/lib/<libs>
//
// The result of 'extract' can be used directly as FIRMWARE_ROOT for build.sh.
// Symlinks are followed (copied as regular files) for the libraries; symlinks inside /usr/qx are skipped and listed.
import fs from 'node:fs';
import path from 'node:path';

// Libraries qxservice needs that Debian bookworm does not ship with the same soname.
export const QX_LIBS = ['libasound.so.2', 'libffi.so.6', 'libgio-2.0.so.0', 'libglib-2.0.so.0', 'libgmodule-2.0.so.0',
  'libgobject-2.0.so.0', 'libjson-c.so.4', 'libpcre.so.1', 'libsbc.so.1'];

export function openExt4(IMG) {
  const fd = fs.openSync(IMG, 'r');
  const rd = (off, len) => { const b = Buffer.alloc(len); fs.readSync(fd, b, 0, len, off); return b; };
  const sb = rd(1024, 1024);
  if (sb.readUInt16LE(56) !== 0xEF53) throw new Error('not an ext4 image: ' + IMG);
  const bs = 1024 << sb.readUInt32LE(24), ipg = sb.readUInt32LE(40), isz = sb.readUInt16LE(88) || 128;
  const is64 = !!(sb.readUInt32LE(96) & 0x80);
  let ds = is64 ? sb.readUInt16LE(254) : 32; if (ds < 32) ds = 32;
  const gdStart = (sb.readUInt32LE(20) + 1) * bs;
  const gdCache = new Map();
  const gd = (g) => {
    if (!gdCache.has(g)) { const b = rd(gdStart + g * ds, ds); gdCache.set(g, b.readUInt32LE(8) + ((is64 && ds >= 64) ? b.readUInt32LE(40) * 4294967296 : 0)); }
    return gdCache.get(g);
  };
  function inode(ino) {
    const g = Math.floor((ino - 1) / ipg), i = (ino - 1) % ipg;
    const b = rd(gd(g) * bs + i * isz, isz);
    return { mode: b.readUInt16LE(0), size: b.readUInt32LE(4) + b.readUInt32LE(108) * 4294967296, flags: b.readUInt32LE(32), iblock: b.slice(40, 100) };
  }
  function extents(ib) {
    const out = [];
    (function walk(buf) {
      if (buf.readUInt16LE(0) !== 0xF30A) return;
      const n = buf.readUInt16LE(2), depth = buf.readUInt16LE(6);
      for (let i = 0; i < n; i++) {
        const e = 12 + i * 12;
        if (depth === 0) { let len = buf.readUInt16LE(e + 4); if (len > 32768) len -= 32768; out.push({ log: buf.readUInt32LE(e), phys: buf.readUInt32LE(e + 8) + buf.readUInt16LE(e + 6) * 4294967296, len }); }
        else walk(rd((buf.readUInt32LE(e + 4) + buf.readUInt16LE(e + 8) * 4294967296) * bs, bs));
      }
    })(ib);
    return out;
  }
  function data(ino) {
    const n = inode(ino); const out = Buffer.alloc(n.size);
    if ((n.mode & 0xF000) === 0xA000 && n.size < 60 && !(n.flags & 0x80000)) return Buffer.from(n.iblock.subarray(0, n.size)); // fast symlink
    if (n.flags & 0x80000) {
      for (const ex of extents(n.iblock)) {
        const start = ex.log * bs; if (start >= n.size) continue;
        const len = Math.min(ex.len * bs, n.size - start);
        fs.readSync(fd, out, start, len, ex.phys * bs);
      }
    } else {
      const ptrs = []; for (let i = 0; i < 12; i++) ptrs.push(n.iblock.readUInt32LE(i * 4));
      const ind = n.iblock.readUInt32LE(48);
      if (ind) { const b = rd(ind * bs, bs); for (let i = 0; i < bs / 4; i++) ptrs.push(b.readUInt32LE(i * 4)); }
      ptrs.forEach((p, i) => { const s = i * bs; if (!p || s >= n.size) return; fs.readSync(fd, out, s, Math.min(bs, n.size - s), p * bs); });
    }
    return out;
  }
  function list(ino) {
    const d = data(ino), es = []; let o = 0;
    while (o + 8 <= d.length) {
      const ci = d.readUInt32LE(o), rl = d.readUInt16LE(o + 4), nl = d[o + 6], ft = d[o + 7];
      if (rl < 8) break;
      if (ci && nl) { const name = d.toString('utf8', o + 8, o + 8 + nl); if (name !== '.' && name !== '..') es.push({ name, ino: ci, type: ft }); }
      o += rl;
    }
    return es;
  }
  // resolve a path, following symlinks (absolute and relative), max 40 hops
  function resolve(p, hops = 0) {
    if (hops > 40) return null;
    const parts = p.split('/').filter(Boolean); let ino = 2; const cur = [];
    for (let k = 0; k < parts.length; k++) {
      const e = list(ino).find((x) => x.name === parts[k]);
      if (!e) return null;
      if (e.type === 7) {
        const target = data(e.ino).toString('utf8');
        const base = target.startsWith('/') ? target : [...cur, target].join('/');
        return resolve(path.posix.normalize('/' + base) + '/' + parts.slice(k + 1).join('/'), hops + 1);
      }
      cur.push(parts[k]); ino = e.ino;
    }
    return ino;
  }
  return {
    read: (p) => { const i = resolve(p); return i ? data(i) : null; },
    list: (p) => { const i = resolve(p); return i ? list(i) : null; },
  };
}

function extractTree(fsx, src, dst, stats) {
  fs.mkdirSync(dst, { recursive: true });
  for (const e of fsx.list(src) || []) {
    const sp = src + '/' + e.name, dp = path.join(dst, e.name);
    if (e.type === 2) extractTree(fsx, sp, dp, stats);
    else if (e.type === 1) { const b = fsx.read(sp); fs.writeFileSync(dp, b); stats.n++; stats.bytes += b.length; }
    else stats.skipped.push(sp);
  }
}

function extractSwu(swu, outDir) {
  const fd = fs.openSync(swu, 'r'); const size = fs.fstatSync(fd).size;
  const align4 = (n) => (n + 3) & ~3; const hdr = Buffer.alloc(110); let pos = 0;
  fs.mkdirSync(outDir, { recursive: true });
  while (pos + 110 <= size) {
    fs.readSync(fd, hdr, 0, 110, pos);
    const magic = hdr.toString('ascii', 0, 6); if (magic !== '070701' && magic !== '070702') break;
    const hx = (o) => parseInt(hdr.toString('ascii', o, o + 8), 16);
    const filesize = hx(54), namesize = hx(94);
    const nb = Buffer.alloc(namesize); fs.readSync(fd, nb, 0, namesize, pos + 110);
    const name = nb.toString('ascii', 0, namesize - 1); const dataPos = pos + align4(110 + namesize);
    if (name === 'TRAILER!!!') break;
    console.log(`${name.padEnd(24)} ${filesize} bytes`);
    if (name === 'rootfs') {
      const out = fs.openSync(path.join(outDir, 'rootfs.ext4'), 'w'); const CH = 1 << 20; const tmp = Buffer.alloc(CH);
      for (let left = filesize, p = dataPos; left > 0;) { const n = Math.min(CH, left); fs.readSync(fd, tmp, 0, n, p); fs.writeSync(out, tmp, 0, n); p += n; left -= n; }
      fs.closeSync(out); console.log('  -> ' + path.join(outDir, 'rootfs.ext4'));
    }
    pos = dataPos + align4(filesize);
  }
}

const [cmd, a, b] = process.argv.slice(2);
if (cmd === 'swu' && a && b) extractSwu(a, b);
else if (cmd === 'ls' && a) {
  const fsx = openExt4(a); const es = fsx.list(b || '/');
  if (!es) { console.error('not found: ' + b); process.exit(1); }
  for (const e of es) console.log(({ 1: 'f', 2: 'd', 7: 'l' })[e.type] || '?', e.name);
} else if (cmd === 'extract' && a && b) {
  const fsx = openExt4(a); const stats = { n: 0, bytes: 0, skipped: [] };
  if (!fsx.list('/usr/qx')) { console.error('/usr/qx not found in ' + a); process.exit(1); }
  extractTree(fsx, '/usr/qx', path.join(b, 'usr', 'qx'), stats);
  console.log(`/usr/qx: ${stats.n} files, ${(stats.bytes / 1048576).toFixed(1)} MB`);
  if (stats.skipped.length) console.log(`  skipped ${stats.skipped.length} non-regular entries: ${stats.skipped.slice(0, 10).join(', ')}${stats.skipped.length > 10 ? ' ...' : ''}`);
  const libDir = path.join(b, 'usr', 'lib'); fs.mkdirSync(libDir, { recursive: true });
  for (const lib of QX_LIBS) {
    const buf = fsx.read('/usr/lib/' + lib) || fsx.read('/lib/' + lib);
    if (!buf) { console.log(`  WARNING: ${lib} not found in /usr/lib or /lib`); continue; }
    fs.writeFileSync(path.join(libDir, lib), buf); console.log(`  lib ${lib} (${buf.length} bytes)`);
  }
  console.log('FIRMWARE_ROOT=' + path.resolve(b));
} else {
  console.log('usage:\n  node fwextract.mjs swu <update.swu> <out-dir>\n  node fwextract.mjs ls <rootfs.ext4> <path>\n  node fwextract.mjs extract <rootfs.ext4> <out-dir>');
  process.exit(cmd ? 1 : 0);
}
