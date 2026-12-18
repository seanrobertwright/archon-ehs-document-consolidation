// Deep layout check: what is actually drawn, not element boxes.
// The audit compares element BOXES at the step marks. This looks at what is actually drawn, at the marks AND every 0.5 s:
//   TEXT  two visible text runs (real glyph extents) from different labels touch or overlap
//   LINE  a drawn SVG line/arrow passes through a visible text run
//   PAD   something sits inside a box closer than 6 px to the box's edge (dots shoved against an edge, cramped chips)
//   TIGHT inside a box marked data-box: closer than 10 px to its edge (the design rule asks for about 14 px)
//   CENTRE inside a box marked data-centre="x" | "y" | "xy": its content is off its centre by more than 8 px
//          (mark the area BELOW a header, or the whole box when it has none)
//   GLOW  a glow still lit at a stop (a pulse frozen mid-way: move the stop past the pulse)
// node deepcheck.mjs [name ...]      (default: every proj/*). Prints one line per distinct problem, then DEEP: clean / N.
import { createRequire } from 'module'; import path from 'path'; import fs from 'fs'; import { pathToFileURL } from 'url';
const require = createRequire(import.meta.url);
import pw from './pwload.mjs';
const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Z]:)/, '$1')), '..');
let names = process.argv.slice(2).filter(a => !a.startsWith('--'));
const marksOnly = process.argv.includes('--marks');
if (!names.length) names = fs.readdirSync(path.join(ROOT, 'proj')).filter(n => fs.existsSync(path.join(ROOT, 'proj', n, 'anim.json')));
const b = await pw.chromium.launch(); const page = await b.newPage({ viewport: { width: 1920, height: 1080 } });
let total = 0;
for (const n of names) {
  const meta = JSON.parse(fs.readFileSync(path.join(ROOT, 'proj', n, 'anim.json'), 'utf8'));
  await page.goto(pathToFileURL(path.join(ROOT, 'proj', n, 'index.html')).href);
  for (let k = 0; k < 120 && !(await page.evaluate((m) => !!(window.__timelines && window.__timelines[m]), n)); k++) await page.waitForTimeout(250);
  await page.evaluate(() => document.fonts.ready);
  const marks = new Set(meta.beats.slice(1).map(x => +Math.max(0, x - 0.02).toFixed(2)));
  const ts = new Set(marks);
  if (!marksOnly) for (let t = 0.5; t < meta.dur; t += 0.5) ts.add(+t.toFixed(2));
  const seen = new Map();
  for (const t of [...ts].sort((a, b) => a - b)) {
    const isMark = marks.has(t);
    const hits = await page.evaluate(({ n, t, isMark }) => {
      window.__timelines[n].pause(t);
      const effOp = (el) => { let o = 1; for (let e = el; e && e.nodeType === 1; e = e.parentElement) { const cs = getComputedStyle(e); if (cs.display === 'none' || cs.visibility === 'hidden') return 0; o *= parseFloat(cs.opacity); if (e.hasAttribute && e.hasAttribute('data-noaudit')) return 0; } return o; };
      const root = document.getElementById('root'); const out = [];
      const TL = window.__timelines[n];
      const moving = (el) => { for (let e = el; e && e !== root; e = e.parentElement) { if (TL.getTweensOf(e).some(tw => t > tw.startTime() + 0.02 && t < tw.endTime() - 0.02)) return true; } return false; };
      const label = (el) => (el.id ? '#' + el.id : el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : el.tagName.toLowerCase());
      // ---- text runs
      const runs = [];
      const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let tn = w.nextNode(); tn; tn = w.nextNode()) {
        if (!tn.textContent.trim()) continue; const el = tn.parentElement; if (effOp(el) < 0.35) continue;
        const r = document.createRange(); r.selectNodeContents(tn);
        for (const q of r.getClientRects()) if (q.width > 2 && q.height > 2) runs.push({ el, txt: tn.textContent.trim().slice(0, 32), x0: q.left, x1: q.right, y0: q.top + q.height * 0.18, y1: q.bottom - q.height * 0.18 });
      }
      const posAnc = (el) => { for (let e = el; e; e = e.parentElement) { const p = getComputedStyle(e).position; if (p !== 'static') return e; } return null; };
      const inline = (el) => getComputedStyle(el).position === 'static';
      for (let i = 0; i < runs.length; i++) for (let j = i + 1; j < runs.length; j++) {
        const a = runs[i], c = runs[j]; if (a.el === c.el || a.el.contains(c.el) || c.el.contains(a.el)) continue;
        if (inline(a.el) && inline(c.el) && posAnc(a.el) === posAnc(c.el)) continue;          // words flowing in one line (code spans)
        const ox = Math.min(a.x1, c.x1) - Math.max(a.x0, c.x0), oy = Math.min(a.y1, c.y1) - Math.max(a.y0, c.y0);
        if (ox > -6 && oy > 0) out.push(`TEXT "${a.txt}" x "${c.txt}" gap ${Math.round(-ox)} px`);
      }
      // ---- drawn lines through text
      for (const p of root.querySelectorAll('path, line, polyline')) {
        if (effOp(p) < 0.35 || p.closest('[data-noaudit]')) continue;
        const cs = getComputedStyle(p); if (cs.stroke === 'none' || parseFloat(cs.strokeOpacity || 1) < 0.2) continue;
        if (p.closest('svg') && p.closest('svg').getBoundingClientRect().width < 60) continue;   // icons
        let L = 0; try { L = p.getTotalLength(); } catch (e) { continue; } if (L < 20) continue;
        let vis = L; const da = (cs.strokeDasharray || 'none').split(/[ ,]+/).map(parseFloat).filter(x => !isNaN(x));
        const PL = parseFloat(p.getAttribute('pathLength') || '0');
        if (PL > 0) { const off = parseFloat(p.getAttribute('stroke-dashoffset') || cs.strokeDashoffset) || 0; vis = da.length === 1 ? Math.max(0, L * (1 - off / PL)) : L; }
        else if (da.length === 1 || (da.length === 2 && da[0] === da[1] && da[0] >= L * 0.9)) vis = Math.max(0, L - (parseFloat(cs.strokeDashoffset) || 0));
        const m = p.getScreenCTM(); if (!m) continue; const svg = p.ownerSVGElement;
        const hitRuns = new Set();
        for (let s = 4; s < vis - 4; s += 5) {
          const q = p.getPointAtLength(s); const pt = svg.createSVGPoint(); pt.x = q.x; pt.y = q.y; const sp = pt.matrixTransform(m);
          for (const r of runs) { const h = r.y1 - r.y0; if (sp.x > r.x0 - 3 && sp.x < r.x1 + 3 && sp.y > r.y0 - h * 0.25 && sp.y < r.y1 + h * 0.25) hitRuns.add(r.txt); }   // within ~3 px of the glyphs
        }
        for (const txt of hitRuns) out.push(`LINE ${label(p)} crosses "${txt}"`);
      }
      // ---- padding inside boxes
      const vis_ = [...root.querySelectorAll('*')].filter(e => !(e instanceof SVGElement && e.tagName !== 'svg') && e.tagName !== 'SCRIPT' && !e.classList.contains('glow') && !e.classList.contains('sbg'));
      const boxes = [], things = [];
      for (const e of vis_) {
        if (e.closest('[data-noaudit]')) continue; const o = effOp(e); if (o < 0.35) continue;
        const r = e.getBoundingClientRect(); if (r.width < 4 || r.height < 4 || (r.width > 1880 && r.height > 1000)) continue;
        const cs = getComputedStyle(e);
        const bw = parseFloat(cs.borderTopWidth) + parseFloat(cs.borderLeftWidth);
        const bcol = cs.borderTopColor, bg = cs.backgroundColor;
        const visBorder = bw > 0 && !/rgba\(.*,\s*0(\.0\d*)?\)$/.test(bcol) && cs.borderTopStyle !== 'none';
        const visBg = bg && !/rgba\(.*,\s*0\)$/.test(bg) && bg !== 'transparent';
        const isBox = (visBorder || visBg || cs.backgroundImage !== 'none') && r.width >= 70 && r.height >= 34 && !e.classList.contains('stn') && cs.borderRadius !== '50%';
        if (isBox) boxes.push({ e, r });
        const leaf = e.tagName === 'svg' || e.classList.contains('stn') || ![...e.children].some(ch => getComputedStyle(ch).display !== 'none');
        if (leaf && !isBox) things.push({ e, r });
      }
      for (const r of runs) things.push({ e: r.el, r: { left: r.x0, right: r.x1, top: r.y0 - (r.y1 - r.y0) * 0.3, bottom: r.y1 + (r.y1 - r.y0) * 0.3, width: r.x1 - r.x0, height: r.y1 - r.y0 }, txt: r.txt });
      for (const th of things) {
        let best = null;
        for (const bx of boxes) {
          if (bx.e === th.e || th.e.contains(bx.e)) continue;
          const a = th.r, B = bx.r;
          if (a.left >= B.left - 0.5 && a.right <= B.right + 0.5 && a.top >= B.top - 0.5 && a.bottom <= B.bottom + 0.5) { if (!best || B.width * B.height < best.r.width * best.r.height) best = bx; }
        }
        if (!best) continue;
        const a = th.r, B = best.r; const g = Math.min(a.left - B.left, B.right - a.right, a.top - B.top, B.bottom - a.bottom);
        const own = th.txt === undefined && th.e.parentElement === best.e && getComputedStyle(best.e).overflow === 'hidden';
        if (moving(th.e)) continue;   // mid-flight past an edge is not a layout problem
        if (g < 6 && !own) out.push(`PAD ${th.txt ? '"' + th.txt + '"' : label(th.e)} is ${Math.round(g)} px from the edge of ${label(best.e)}`);
        else if (g < 10 && !own && best.e.hasAttribute('data-box')) out.push(`TIGHT ${th.txt ? '"' + th.txt + '"' : label(th.e)} is ${Math.round(g)} px from the edge of ${label(best.e)} (keep about 14 px)`);
      }
      // ---- content centred inside boxes marked data-centre
      for (const bx of root.querySelectorAll('[data-centre]')) {
        if (effOp(bx) < 0.35) continue; const B = bx.getBoundingClientRect(); const axis = bx.getAttribute('data-centre') || 'xy';
        let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9, k = 0;
        for (const th of things) {
          if (th.e === bx || th.e.contains(bx)) continue; const a = th.r;
          if (a.left >= B.left - 0.5 && a.right <= B.right + 0.5 && a.top >= B.top - 0.5 && a.bottom <= B.bottom + 0.5) { x0 = Math.min(x0, a.left); x1 = Math.max(x1, a.right); y0 = Math.min(y0, a.top); y1 = Math.max(y1, a.bottom); k++; }
        }
        if (!k) continue;
        const dx = ((x0 - B.left) - (B.right - x1)) / 2, dy = ((y0 - B.top) - (B.bottom - y1)) / 2;
        if (axis.includes('x') && Math.abs(dx) > 8) out.push(`CENTRE content of ${label(bx)} is ${Math.abs(Math.round(dx))} px ${dx > 0 ? 'right' : 'left'} of centre`);
        if (axis.includes('y') && Math.abs(dy) > 8) out.push(`CENTRE content of ${label(bx)} is ${Math.abs(Math.round(dy))} px ${dy > 0 ? 'below' : 'above'} centre`);
      }
      // ---- a glow pulse frozen at a stop
      if (isMark) {   // only a glow caught MID-tween at the stop (a deliberately held glow is fine)
        const tl = window.__timelines[n];
        for (const g of root.querySelectorAll('.glow')) {
          if (effOp(g) < 0.3) continue;
          const mid = tl.getTweensOf(g).some(tw => t > tw.startTime() + 0.02 && t < tw.endTime() - 0.02);
          if (mid) out.push(`GLOW ${label(g)} is caught mid-pulse at a stop (move the stop past its pulse)`);
        }
      }
      return out;
    }, { n, t, isMark });
    for (const h of hits) if (!seen.has(h)) seen.set(h, t);
  }
  for (const [h, t] of seen) console.log(`${n} t=${t.toFixed(1)}  ${h}`);
  total += seen.size;
}
console.log(total ? `DEEP: ${total} problems` : 'DEEP: clean'); await b.close();
