// The player's step behaviour: step 1 plays by itself and WAITS at its end; the bar's right side names the next step;
// Space plays it; the presenter view shows the same. Prints WAIT: ok or WAIT: bad.
// node wait_test.mjs http://127.0.0.1:8917/ [name]   (default: the first animation in ORDER.txt with 2+ steps)
import path from 'path'; import fs from 'fs';
import pw from './pwload.mjs';
const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Z]:)/, '$1')), '..');
const base = process.argv[2];
const names = fs.readFileSync(path.join(ROOT, 'ORDER.txt'), 'utf8').split(/\r?\n/).filter(l => l.trim() && !l.trim().startsWith('#')).map(l => l.split(/[\s|]+/)[0]);
const n = process.argv[3] || names.find(x => { try { return JSON.parse(fs.readFileSync(path.join(ROOT, 'proj', x, 'anim.json'), 'utf8')).beats.length > 2; } catch (e) { return false; } });
const meta = JSON.parse(fs.readFileSync(path.join(ROOT, 'proj', n, 'anim.json'), 'utf8'));
const R = { name: n }; const errs = [];
const b = await pw.chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1920, height: 1080 } });
const pres = await ctx.newPage(); await pres.goto(base + 'presenter.html');
const p = await ctx.newPage(); p.on('pageerror', e => errs.push(e.message));
await p.goto(base + n + '.html');
const st = () => p.evaluate((n) => ({ t: +window.__timelines[n].time().toFixed(2), l: document.getElementById('tll').textContent, r: document.getElementById('tlr').textContent }), n);
await p.waitForTimeout((meta.beats[1] + 1.5) * 1000); R.afterStep1 = await st();
await p.waitForTimeout(2500); R.stillWaiting = await st();
R.presBar = await pres.textContent('#now');
await p.keyboard.press(' '); await p.waitForTimeout(1200); R.afterSpace = await st();
const ok = Math.abs(R.afterStep1.t - meta.beats[1]) < 0.05 && R.stillWaiting.t === R.afterStep1.t && R.afterStep1.r.includes(meta.marks[2])
  && R.afterSpace.t > R.afterStep1.t && R.presBar.includes('Next') && !errs.length;
R.errs = errs; console.log(JSON.stringify(R, null, 1)); console.log(ok ? 'WAIT: ok' : 'WAIT: bad'); await b.close();
