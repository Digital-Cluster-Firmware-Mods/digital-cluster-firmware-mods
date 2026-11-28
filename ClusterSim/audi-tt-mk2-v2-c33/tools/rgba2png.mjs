#!/usr/bin/env node
// node rgba2png.mjs <frame.rgba> <out.png> [--alpha]
// Converts the EGL shim's frame dump (top-down RGBA, size from frame.txt next to it) to PNG. No dependencies.
// Alpha is forced opaque by default; --alpha keeps it (alpha 0 = where the video layer (CarPlay/HDMI) would show through).
import fs from 'node:fs';
import zlib from 'node:zlib';

const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
const crc32 = (b) => { let c = 0xFFFFFFFF; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 255] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; };
const chunk = (t, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const tb = Buffer.from(t, 'latin1'); const c = Buffer.alloc(4); c.writeUInt32BE(crc32(Buffer.concat([tb, d]))); return Buffer.concat([l, tb, d, c]); };
export function encodePng(w, h, rgba) {
  const ih = Buffer.alloc(13); ih.writeUInt32BE(w, 0); ih.writeUInt32BE(h, 4); ih[8] = 8; ih[9] = 6;
  const raw = Buffer.alloc((w * 4 + 1) * h);
  for (let y = 0; y < h; y++) rgba.copy(raw, y * (w * 4 + 1) + 1, y * w * 4, (y + 1) * w * 4);
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ih), chunk('IDAT', zlib.deflateSync(raw, { level: 6 })), chunk('IEND', Buffer.alloc(0))]);
}

import { fileURLToPath } from 'node:url';
import path from 'node:path';
const isCli = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
const [inp, out, opt] = isCli ? process.argv.slice(2) : [];
if (!isCli) { /* imported as a library */ }
else if (inp && out) {
  const txt = inp.replace(/\.rgba$/, '.txt');
  const [frame, w, h] = fs.existsSync(txt) ? fs.readFileSync(txt, 'utf8').trim().split(/\s+/).map(Number) : [-1, 1920, 720];
  const buf = fs.readFileSync(inp);
  if (buf.length !== w * h * 4) { console.error(`size mismatch: ${buf.length} bytes, expected ${w}x${h}x4 (frame being rewritten? retry)`); process.exit(1); }
  if (opt !== '--alpha') for (let i = 3; i < buf.length; i += 4) buf[i] = 255;
  fs.writeFileSync(out, encodePng(w, h, buf));
  console.log('frame', frame, `${w}x${h}`, '->', out);
} else {
  console.log('usage: node rgba2png.mjs <frame.rgba> <out.png> [--alpha]');
}
