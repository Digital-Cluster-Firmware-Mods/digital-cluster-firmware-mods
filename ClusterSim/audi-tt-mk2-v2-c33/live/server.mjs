#!/usr/bin/env node
// Minimal live console for the running emulator:   node live/server.mjs [port]   -> http://localhost:8787
// Env: TT_CONTAINER (default tt-v2-emu), OUT_DIR (default ../out = the folder mounted as /out).
// Shows the latest frame (frame.rgba from the EGL shim) and sends commands to the fake MCU via "docker exec ... mcuctl.py".
import http from 'node:http'; import fs from 'node:fs'; import path from 'node:path';
import { execFile } from 'node:child_process'; import { fileURLToPath } from 'node:url';
import { encodePng } from '../tools/rgba2png.mjs';
const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(process.env.OUT_DIR || path.join(HERE, '..', 'out'));
const PORT = +(process.argv[2] || 8787), CT = process.env.TT_CONTAINER || 'tt-v2-emu';
const env = { ...process.env, MSYS_NO_PATHCONV: '1' };   // Git Bash on Windows would mangle /stack/... paths
const run = (args) => new Promise((res) => execFile('docker', args, { env, maxBuffer: 16 << 20 }, (e, so, se) => res({ ok: !e, out: String(so) + String(se) })));
const exec = (...a) => run(['exec', CT, ...a]);
let cache = { n: -1, buf: null };
function frame() {
  const [n, w, h] = fs.readFileSync(path.join(OUT, 'frame.txt'), 'utf8').trim().split(/\s+/).map(Number);
  if (n !== cache.n) { const d = fs.readFileSync(path.join(OUT, 'frame.rgba')); if (d.length === w * h * 4) { for (let i = 3; i < d.length; i += 4) d[i] = 255; cache = { n, buf: encodePng(w, h, d) }; } }
  return cache;
}
const body = (req) => new Promise((r) => { let s = ''; req.on('data', (c) => (s += c)); req.on('end', () => { try { r(JSON.parse(s || '{}')); } catch { r({}); } }); });
const PAGE = `<!doctype html><meta charset="utf-8"><title>TT V2 emulator</title>
<style>body{margin:0;background:#111;color:#eee;font:14px system-ui,sans-serif}main{display:grid;grid-template-columns:1fr 320px;gap:12px;padding:12px}
img{width:100%;aspect-ratio:1920/720;background:#000;border:1px solid #333}.p{background:#1c1c1e;border:1px solid #333;border-radius:8px;padding:10px;margin-bottom:10px}
h3{margin:0 0 8px;font-size:12px;color:#999;text-transform:uppercase}button{background:#2c2c2e;color:#eee;border:1px solid #444;border-radius:6px;padding:6px 9px;cursor:pointer;margin:2px}
input{background:#000;color:#eee;border:1px solid #444;border-radius:4px;padding:4px}#log{font:11px ui-monospace,monospace;color:#8c8;white-space:pre-wrap;max-height:220px;overflow:auto}
@media(max-width:900px){main{grid-template-columns:1fr}}</style>
<main><section><img id="scr"><div id="st" style="color:#999;font-size:12px"></div><div id="log"></div></section><aside>
<div class="p"><h3>Ignition / data</h3><button onclick="c('acc on')">ACC on</button><button onclick="c('acc off')">ACC off</button><br>
speed <input id="sp" type="number" value="80" style="width:60px"> rpm <input id="rp" type="number" value="2500" style="width:70px"> <button onclick="c('speed '+sp.value+'; rpm '+rp.value)">send</button></div>
<div class="p"><h3>Stalk (hub 124 via MCU)</h3>
<button onclick="k('up')">up</button><button onclick="k('down')">down</button><button onclick="k('ok')">OK</button><button onclick="k('back')">back</button><br>
<button onclick="k('right')">long up (code 3)</button><button onclick="k('left')">long down (code 4)</button><button onclick="c('wheel ok 1; wheel ok 3')">OK long</button><br>
<label><input type="checkbox" id="fo" checked> re-focus view box 0 before keys (emulation workaround)</label></div>
<div class="p"><h3>Helpers</h3><button onclick="x('state')">state</button><button onclick="x('fixtitle')">fix title bar</button><button onclick="x('focus')">focus box 0</button></div>
<div class="p"><h3>Raw mcuctl</h3><input id="cm" style="width:100%" placeholder="e.g. temp 5; time 10:30; raw 261 01" onkeydown="if(event.key==='Enter')c(cm.value)"></div>
</aside></main><script>
const L=(s)=>{log.textContent=s+'\\n'+log.textContent.slice(0,5000)};
async function post(u,o){const r=await fetch(u,{method:'POST',body:JSON.stringify(o)});return (await r.json()).out}
async function c(cmd){L(await post('/cmd',{cmd}))}
async function k(n){if(fo.checked)L(await post('/helper',{name:'focus'}));c('wheel '+n)}
async function x(name){L(await post('/helper',{name}))}
let last=-1;setInterval(async()=>{try{const s=await (await fetch('/status')).json();st.textContent='frame '+s.frame+' | '+s.container;if(s.frame!==last){last=s.frame;scr.src='/frame.png?'+s.frame}}catch(e){}},1000);
</script>`;
http.createServer(async (req, res) => {
  const u = new URL(req.url, 'http://x'); const json = (o) => { res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(o)); };
  try {
    if (u.pathname === '/') { res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }); return res.end(PAGE); }
    if (u.pathname === '/frame.png') { const f = frame(); res.writeHead(200, { 'Content-Type': 'image/png', 'Cache-Control': 'no-store' }); return res.end(f.buf); }
    if (u.pathname === '/status') { const s = await run(['ps', '--filter', 'name=^' + CT + '$', '--format', '{{.Status}}']); let n = -1; try { n = frame().n; } catch {} return json({ frame: n, container: s.out.trim() || 'not running' }); }
    if (u.pathname === '/cmd') { const b = await body(req); return json(await exec('python3', '/stack/mcuctl.py', String(b.cmd || 'state'))); }
    if (u.pathname === '/helper') { const b = await body(req); const n = { state: 'state.py', fixtitle: 'fixtitle.py', focus: 'focus.py' }[b.name]; return json(n ? await exec('python3', '/stack/' + n) : { out: 'unknown helper' }); }
    res.writeHead(404); res.end();
  } catch (e) { res.writeHead(500); res.end(String(e)); }
}).listen(PORT, '127.0.0.1', () => console.log(`live console for container ${CT} (frames from ${OUT}): http://localhost:${PORT}`));
