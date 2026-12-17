import { spawn } from 'node:child_process';
import { writeFileSync } from 'node:fs';
const OUT = process.env.HOME + '/cast-companion-test', B = 'http://127.0.0.1:8765';
const chrome = spawn('chromium', ['--headless=new', '--remote-debugging-port=9333', '--user-data-dir=' + OUT + '/profile',
  '--no-first-run', '--hide-scrollbars', 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ver; for (let i = 0; i < 50 && !ver; i++) { try { ver = await (await fetch('http://127.0.0.1:9333/json/version')).json(); } catch { await sleep(200); } }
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
const shot = async (s, name) => { const r = await cmd('Page.captureScreenshot', {}, s); writeFileSync(`${OUT}/${name}.png`, Buffer.from(r.result.data, 'base64')); };
const tvSlide = s => ev(s, `[location.hash, [...document.querySelectorAll('.slide')].findIndex(x=>x.classList.contains('is-current'))+1, document.querySelector('.stage').classList.contains('reflow'), document.querySelector('.stage').style.getPropertyValue('--k'), getComputedStyle(document.querySelector('.deck-nav')).display]`);
const remote = s => ev(s, `[document.getElementById('counter').textContent, document.getElementById('title').textContent.slice(0,40), document.getElementById('notes').textContent.slice(0,50), document.getElementById('secs').textContent, document.getElementById('toggle').textContent, document.getElementById('conn').textContent]`);
const ok = (c, msg) => console.log((c ? 'PASS ' : 'FAIL ') + msg);

const tv = await page(B + '/tv?v=1', 959, 539, 2, false);
const rm = await page(B + '/remote', 390, 844, 3, true);
let t = await tvSlide(tv), r = await remote(rm);
console.log('TV', t, '\nRM', r);
ok(t[1] === 1 && t[2] === false && Math.abs(+t[3] - 0.749) < 0.01 && t[4] === 'none', 'TV fit at 959x539: no reflow, k≈0.75, chrome hidden');
await shot(tv, '1-tv-start'); await shot(rm, '1-remote-start');

await ev(rm, `document.getElementById('next').click()`); await sleep(1200);
t = await tvSlide(tv); r = await remote(rm); console.log('TV', t, '\nRM', r);
ok(t[1] === 2 && r[0] === '2 / 8', 'Next on /remote moves /tv to slide 2');
await ev(rm, `document.getElementById('next').click()`); await sleep(1200);
t = await tvSlide(tv); r = await remote(rm); console.log('TV', t, '\nRM', r);
ok(t[1] === 3 && r[2].startsWith('The account effect'), 'slide 3: notes follow');
await shot(tv, '2-tv-slide3'); await shot(rm, '2-remote-slide3');

await ev(rm, `document.querySelectorAll('#list button')[5].click()`); await sleep(1200);
t = await tvSlide(tv); r = await remote(rm); ok(t[1] === 6 && r[2].startsWith('#396 fixes'), 'jump list → slide 6, notes follow');
await ev(rm, `document.getElementById('prev').click()`); await sleep(1000);
t = await tvSlide(tv); r = await remote(rm); ok(t[1] === 5 && r[2].startsWith('No notes'), 'Previous → slide 5, "no notes"');

// speed: down to 2 s, then play and watch the TV advance on its own
for (let i = 0; i < 10; i++) { await ev(rm, `document.getElementById('slower').click()`); await sleep(150); }
await sleep(500); r = await remote(rm); ok(r[3].startsWith('2 s'), 'speed − reaches 2 s: ' + r[3]);
await ev(rm, `document.getElementById('toggle').click()`); const t0 = Date.now(); await sleep(600);
r = await remote(rm); ok(r[4].includes('Pause'), 'play shows Pause');
await sleep(2000); t = await tvSlide(tv); ok(t[1] === 6, `auto-advance at 2 s: TV on ${t[1]} after ${Date.now()-t0} ms`);
await sleep(2000); t = await tvSlide(tv); r = await remote(rm); ok(t[1] === 7 && r[0] === '7 / 8', 'TV and remote agree after 2nd tick: ' + t[1] + ' / ' + r[0]);
await shot(rm, '3-remote-playing');
// speed up to 5 s while playing: next tick should wait ~5 s
await ev(rm, `document.getElementById('faster').click()`); await ev(rm, `document.getElementById('faster').click()`); await sleep(400);
r = await remote(rm); ok(r[3].startsWith('5 s'), 'speed + → 5 s: ' + r[3]);
await sleep(3000); t = await tvSlide(tv); ok(t[1] === 7, 'still slide 7 after 3 s at 5 s/slide');
await sleep(2600); t = await tvSlide(tv); ok(t[1] === 8, 'slide 8 after ~5 s');
await sleep(5200); t = await tvSlide(tv); ok(t[1] === 1, 'loops back to slide 1 after the last');
await ev(rm, `document.getElementById('toggle').click()`); await sleep(500);
r = await remote(rm); ok(r[4].includes('Play'), 'pause');
await sleep(2500); t = await tvSlide(tv); ok(t[1] === 1, 'paused: TV stays on 1');
console.log('conn:', r[5]);
await shot(tv, '4-tv-end'); await shot(rm, '4-remote-end');

// polling fallback for the TV
const tv2 = await page(B + '/tv?poll=1', 959, 539, 2, false);
await ev(rm, `document.getElementById('next').click()`); await sleep(1500);
t = await tvSlide(tv2); ok(t[1] === 2, 'TV with ?poll=1 follows too');
ws.close(); chrome.kill(); process.exit(0);
