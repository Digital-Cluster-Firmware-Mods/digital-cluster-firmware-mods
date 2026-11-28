#!/usr/bin/env node
// node savedata.mjs <in.bin> <out.bin> [theme=a7|a8] [lang=<n>] [cartype=<n>] [ambient=RRGGBB] [pointer=RRGGBB]
//                   [carcolor=<n>] [follow=0|1] [mirror=<n>] [byte=<fileoffset>:<value>]
// Edits passat's saved settings /media/qxlog/db_data.bin (CSaveData, 1608 bytes) and fixes the checksum.
// Without a valid file passat boots with factory defaults (Chinese UI, car type A3 ...).
//   copy out:  docker cp <ctr>:/media/qxlog/db_data.bin db.bin      (exists after the first run)
//   copy in:   docker stop -t 8 <ctr>; docker cp db.bin <ctr>:/media/qxlog/db_data.bin; docker start <ctr>
// Layout (file offset = object offset - 8), found on the build listed in README.md - verify on other builds:
//   header 55 aa 55 aa, trailer aa 55 aa 55; checksum = CRC-7 (poly 0x09, c = tab[(b ^ (c<<1)) & 0xff]) over file[36 .. 36+1562) -> file[1598]
//   theme 1568 (0 = "A7", 1 = "A8")  lang 98 (stored value = index in language.xml + 1; 6 = German verified, so English is probably 2)
//   cartype 137 (index in the <AUDI> list of the car-type config; 0 = A3, 1 = TT)  ambient 68 (u32 LE 0x00RRGGBB)
//   pointer 72 (u32 0x00RRGGBB)  carcolor 76 (u32 index into conf_value.xml <CAR_COLOR>)  follow 131 (u8 pointer follows ambient)
//   mirror 219 (u8 saved phone-mirroring type, 0 = CarPlay; 0xFF = none -> passat keeps showing the type selection list)
//   time source 1492 (u8: 0 own clock, 1 vehicle - see the hub 8 notes in README.md)
import fs from 'node:fs';
const TAB = Buffer.from([...Array(256).keys()].map((i) => { let c = i; for (let k = 0; k < 8; k++) c = (c & 0x80 ? (c << 1) ^ 0x12 : c << 1) & 0xff; return c >> 1; }));
const crc7 = (b) => { let c = 0; for (const x of b) c = TAB[(x ^ (c << 1)) & 0xff]; return c; };
const [, , inp, out, ...args] = process.argv;
if (!inp) { console.log('usage: node savedata.mjs <in.bin> [out.bin] [key=value ...]'); process.exit(0); }
const d = Buffer.from(fs.readFileSync(inp));
if (d.length !== 1608 || d.readUInt32BE(0) !== 0x55aa55aa) console.log(`WARNING: unexpected size/header (${d.length} bytes) - different firmware build?`);
console.log('checksum before ok:', crc7(d.subarray(36, 36 + 1562)) === d[1598]);
const OFF = { theme: 1568, lang: 98, cartype: 137, follow: 131, mirror: 219, timesrc: 1492 };
const OFF32 = { ambient: 68, pointer: 72, carcolor: 76 };
const hex = (k) => '0x' + d.readUInt32LE(OFF32[k]).toString(16).padStart(6, '0');
for (const a of args) {
  const [k, v] = a.split('=');
  if (k === 'theme') d[OFF.theme] = v.toLowerCase() === 'a8' ? 1 : 0;
  else if (k === 'ambient' || k === 'pointer') d.writeUInt32LE(parseInt(v.replace(/^0x|^#/i, ''), 16) >>> 0, OFF32[k]);
  else if (k === 'carcolor') d.writeUInt32LE(+v, OFF32.carcolor);
  else if (k === 'byte') { const [o, x] = v.split(':').map(Number); console.log('  file', o, d[o], '->', x); d[o] = x; }
  else if (k in OFF) d[OFF[k]] = +v;
  else console.log('unknown option', k);
}
d[1598] = crc7(d.subarray(36, 36 + 1562));
console.log('theme', d[OFF.theme] ? 'A8' : 'A7', '| lang', d[OFF.lang], '| cartype', d[OFF.cartype], '| ambient', hex('ambient'), '| pointer', hex('pointer'),
  '| carcolor', d.readUInt32LE(OFF32.carcolor), '| follow', d[OFF.follow], '| mirror', d[OFF.mirror], '| timesrc', d[OFF.timesrc], '| crc', d[1598].toString(16));
if (out) { fs.writeFileSync(out, d); console.log('written', out); }
