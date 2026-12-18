// Smoke test every present page in ORDER.txt (12/1 pm): no page errors, the timeline shows the right step count,
// End reaches the last step's label, and N / P go to the right neighbours. node smoke_all.mjs http://127.0.0.1:8917/
import { createRequire } from 'module'; import path from 'path'; import fs from 'fs';
const require = createRequire(import.meta.url);
import pw from './pwload.mjs';
const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Z]:)/, '$1')), '..');
const base = process.argv[2];
const order = fs.readFileSync(path.join(ROOT, 'ORDER.txt'), 'utf8').split('\n').filter(l => l.trim() && !l.startsWith('#')).map(l => l.split(/\s+/)[0]);
const b = await pw.chromium.launch(); const p = await b.newPage({ viewport: { width: 1920, height: 1080 } });
let bad = 0;
for (let i = 0; i < order.length; i++) {
  const n = order[i]; const meta = JSON.parse(fs.readFileSync(path.join(ROOT, 'proj', n, 'anim.json'), 'utf8'));
  const steps = meta.beats.length - 1, last = meta.marks[meta.marks.length - 1]; const errs = [];
  const h = e => errs.push(e.message); p.on('pageerror', h);
  await p.goto(base + n + '.html'); await p.waitForTimeout(700);
  await p.keyboard.press('End'); await p.waitForTimeout(300);
  const t = await p.evaluate(() => document.getElementById('tll').textContent);
  const okSteps = t.includes(`Step ${steps} of ${steps}`) && t.includes(last);
  let nextOk = true, prevOk = true;
  if (i < order.length - 1) { await p.keyboard.press('n'); await p.waitForTimeout(400); nextOk = p.url().endsWith(order[i + 1] + '.html'); await p.goto(base + n + '.html'); await p.waitForTimeout(300); }
  if (i > 0) { await p.keyboard.press('p'); await p.waitForTimeout(400); prevOk = p.url().endsWith(order[i - 1] + '.html'); }
  p.off('pageerror', h);
  const ok = okSteps && nextOk && prevOk && !errs.length; if (!ok) bad++;
  console.log(`${ok ? 'ok ' : 'BAD'} ${n} steps=${steps} end="${t.slice(0, 70)}" next=${nextOk} prev=${prevOk}${errs.length ? ' errs=' + errs.join('|') : ''}`);
}
console.log(bad ? `SMOKE: ${bad} bad` : `SMOKE: all ${order.length} ok`); await b.close();
