// Two-tab headless test of cast-present: a TV tab (959x539, dpr 2, the DashCast window) and a
// phone tab (390x844) driving it through the companion server, over the Chrome DevTools Protocol.
//
//   node plugins/cast/tests/drive.mjs
//
// Env: CHROMIUM (default "chromium"), CDP_PORT (default 9333), CAST_TEST_OUT (screenshots and
// the browser profile; default a fresh temp dir). Starts its own companion on 127.0.0.1 with the
// fixture deck. Nothing is cast. Exits 1 if any check fails.
import { spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const COMPANION = join(HERE, '..', 'skills', 'cast-present', 'scripts', 'companion.py');
const DECK = join(HERE, 'fixtures', 'deck', 'deck.html');
const OUT = process.env.CAST_TEST_OUT || mkdtempSync(join(tmpdir(), 'cast-drive-'));
const CDP = +(process.env.CDP_PORT || 9333), TOKEN = 'drive-token';
mkdirSync(OUT, { recursive: true });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const freePort = () => new Promise(r => { const s = createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });

// ---- companion
const PORT = await freePort(), B = `http://127.0.0.1:${PORT}`;
const log = [];
const comp = spawn('python3', [COMPANION, DECK, '--bind', '127.0.0.1', '--port', String(PORT), '--token', TOKEN], { stdio: ['ignore', 'pipe', 'pipe'] });
comp.stderr.on('data', d => log.push(...d.toString().split('\n').filter(Boolean)));
let banner = '';
comp.stdout.on('data', d => { banner += d; });
for (let i = 0; i < 50 && !banner.includes('Remote:'); i++) await sleep(100);
if (!banner.includes('Remote:')) { console.error('companion did not start:\n' + banner + log.join('\n')); comp.kill(); process.exit(1); }

// ---- browser
const chrome = spawn(process.env.CHROMIUM || 'chromium', ['--headless=new', `--remote-debugging-port=${CDP}`,
  '--user-data-dir=' + join(OUT, 'profile'), '--no-first-run', '--hide-scrollbars', 'about:blank'], { stdio: 'ignore' });
const done = code => { try { ws.close(); } catch {} chrome.kill(); comp.kill(); process.exit(code); };
let ver; for (let i = 0; i < 75 && !ver; i++) { try { ver = await (await fetch(`http://127.0.0.1:${CDP}/json/version`)).json(); } catch { await sleep(200); } }
if (!ver) { console.error('chromium did not open the DevTools port ' + CDP); chrome.kill(); comp.kill(); process.exit(1); }
const ws = new WebSocket(ver.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map();
ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); } };
const cmd = (method, params = {}, sessionId) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params, sessionId })); });
async function page(url, w, h, dpr, mobile) {
  const { result: { targetId } } = await cmd('Target.createTarget', { url: 'about:blank' });
  const { result: { sessionId: s } } = await cmd('Target.attachToTarget', { targetId, flatten: true });
  await cmd('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: dpr, mobile }, s);
  await cmd('Page.navigate', { url }, s); await sleep(1500); return s;
}
const ev = async (s, expr) => (await cmd('Runtime.evaluate', { expression: expr, returnByValue: true }, s)).result.result.value;
const shot = async (s, name) => { const r = await cmd('Page.captureScreenshot', {}, s); writeFileSync(join(OUT, name + '.png'), Buffer.from(r.result.data, 'base64')); };
const tvSlide = s => ev(s, `[location.hash, [...document.querySelectorAll('.slide')].findIndex(x=>x.classList.contains('is-current'))+1, document.querySelector('.stage').classList.contains('reflow'), document.querySelector('.stage').style.getPropertyValue('--k'), getComputedStyle(document.querySelector('.deck-nav')).display]`);
const remote = s => ev(s, `[document.getElementById('counter').textContent, document.getElementById('title').textContent.slice(0,40), document.getElementById('notes').textContent.slice(0,50), document.getElementById('secs').textContent, document.getElementById('toggle').textContent, document.getElementById('conn').textContent, document.getElementById('err').textContent, location.search]`);
let pass = 0, fail = 0;
const ok = (c, msg) => { c ? pass++ : fail++; console.log((c ? 'PASS ' : 'FAIL ') + msg); };

// ---- the seed's 16 checks, against the fixture deck
const tv = await page(B + '/tv?v=1', 959, 539, 2, false);
const rm = await page(B + '/r', 390, 844, 3, true);           // the short URL: 302 to /remote?k=<token>
let t = await tvSlide(tv), r = await remote(rm);
console.log('TV', t, '\nRM', r);
ok(t[1] === 1 && t[2] === false && Math.abs(+t[3] - 0.749) < 0.01 && t[4] === 'none', 'TV fit at 959x539: no reflow, k≈0.75, chrome hidden');
await shot(tv, '1-tv-start'); await shot(rm, '1-remote-start');

await ev(rm, `document.getElementById('next').click()`); await sleep(1200);
t = await tvSlide(tv); r = await remote(rm); console.log('TV', t, '\nRM', r);
ok(t[1] === 2 && r[0] === '2 / 8', 'Next on /remote moves /tv to slide 2');
await ev(rm, `document.getElementById('next').click()`); await sleep(1200);
t = await tvSlide(tv); r = await remote(rm); console.log('TV', t, '\nRM', r);
ok(t[1] === 3 && r[2].startsWith('The phone sends'), 'slide 3: notes follow');
await shot(tv, '2-tv-slide3'); await shot(rm, '2-remote-slide3');

await ev(rm, `document.querySelectorAll('#list button')[5].click()`); await sleep(1200);
t = await tvSlide(tv); r = await remote(rm); ok(t[1] === 6 && r[2].startsWith('Plain paragraph'), 'jump list → slide 6, notes follow');
await ev(rm, `document.getElementById('prev').click()`); await sleep(1000);
t = await tvSlide(tv); r = await remote(rm); ok(t[1] === 5 && r[2].startsWith('No notes'), 'Previous → slide 5, "no notes"');

// speed: down to 2 s, then play and watch the TV advance on its own
for (let i = 0; i < 10; i++) { await ev(rm, `document.getElementById('slower').click()`); await sleep(150); }
await sleep(500); r = await remote(rm); ok(r[3].startsWith('2 s'), 'speed − reaches 2 s: ' + r[3]);
await ev(rm, `document.getElementById('toggle').click()`); const t0 = Date.now(); await sleep(600);
r = await remote(rm); ok(r[4].includes('Pause'), 'play shows Pause');
await sleep(2000); t = await tvSlide(tv); ok(t[1] === 6, `auto-advance at 2 s: TV on ${t[1]} after ${Date.now() - t0} ms`);
await sleep(2000); t = await tvSlide(tv); r = await remote(rm); ok(t[1] === 7 && r[0] === '7 / 8', 'TV and remote agree after 2nd tick: ' + t[1] + ' / ' + r[0]);
await shot(rm, '3-remote-playing');
// speed up to 5 s while playing, with two rapid taps whose replies are slow (a phone on bad
// Wi-Fi): the second tap must build on the first (2 → 3 → 5), not on the stale reply (2 → 3, 3).
await ev(rm, `(function(){ var f = window.fetch; window.__realFetch = f;
  window.fetch = function(u, o){ return f(u, o).then(function(r){
    return String(u).indexOf('/api/cmd') >= 0 ? new Promise(function(ok){ setTimeout(function(){ ok(r); }, 600); }) : r; }); }; })()`);
// both taps in one task, so no state update can arrive between them
await ev(rm, `(function(){ var b = document.getElementById('faster'); b.click(); b.click(); })()`);
let srv = null;
for (let i = 0; i < 40; i++) { srv = await (await fetch(B + '/api/state')).json(); if (srv.seconds === 5) break; await sleep(100); }
await sleep(1500); srv = await (await fetch(B + '/api/state')).json();   // settled: no late 3 after the 5
await ev(rm, `window.fetch = window.__realFetch; 0`); await sleep(300);
r = await remote(rm); ok(srv.seconds === 5 && r[3].startsWith('5 s'), `rapid speed taps with delayed replies → 5 s (server ${srv.seconds}, remote ${r[3]})`);
await sleep(3000); t = await tvSlide(tv); ok(t[1] === 7, 'still slide 7 after 3 s at 5 s/slide');
await sleep(2600); t = await tvSlide(tv); ok(t[1] === 8, 'slide 8 after ~5 s');
await sleep(5200); t = await tvSlide(tv); ok(t[1] === 1, 'auto-advance loops back to slide 1 after the last');
await ev(rm, `document.getElementById('toggle').click()`); await sleep(500);
r = await remote(rm); ok(r[4].includes('Play'), 'pause');
await sleep(2500); t = await tvSlide(tv); ok(t[1] === 1, 'paused: TV stays on 1');
console.log('conn:', r[5]);
await shot(tv, '4-tv-end'); await shot(rm, '4-remote-end');

// polling fallback for the TV
const tv2 = await page(B + '/tv?poll=1', 959, 539, 2, false);
await ev(rm, `document.getElementById('next').click()`); await sleep(1500);
t = await tvSlide(tv2); ok(t[1] === 2, 'TV with ?poll=1 follows too');

// ---- new: the remote sends its token
r = await remote(rm);
const refused = log.filter(l => l.includes('cmd refused') || / 403 /.test(l));
const accepted = log.filter(l => l.includes('cmd {'));
ok(r[7] === '?k=' + TOKEN && accepted.length > 0 && refused.length === 0 && t[1] === 2,
   `remote carries its token (${r[7]}): the TV moved, ${accepted.length} cmds accepted, ${refused.length} refused`);

// ---- new: a remote without the token can't drive the deck
const rm2 = await page(B + '/remote', 390, 844, 3, true);
await ev(rm2, `document.getElementById('next').click()`); await sleep(1200);
t = await tvSlide(tv2); const r2 = await remote(rm2);
ok(t[1] === 2 && r2[6].includes('token') && log.some(l => l.includes('cmd refused')),
   'a remote without the token gets 403: TV stays on 2, the page says why');

console.log(`\n${pass} passed, ${fail} failed (screenshots: ${OUT})`);
done(fail ? 1 : 0);
