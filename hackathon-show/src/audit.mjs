// Layout audit for one animation page: node audit.mjs <index.html> <timelineName> <t1,t2,...>
// At each time: seeks the GSAP timeline and measures every visible element.
// Reports: (1) CENTRE: the visible content's left vs right margin (and top vs bottom) when off by > 24 px;
// (2) GROUP: children of an element marked data-center="x" whose union is off its centre by > 6 px;
// (3) OVERLAP: two visible text boxes intersecting; (4) SPILL: text running outside the nearest box/pill/chip/card;
// (5) EDGE: anything visible outside the 1920x1080 canvas. Elements with data-noaudit (and descendants) are skipped.
import { createRequire } from 'module';
import path from 'path';
import { pathToFileURL } from 'url';
const require = createRequire(import.meta.url);
import pw from './pwload.mjs';
const [, , file, name, timesArg] = process.argv;
const times = timesArg.split(',').map(Number);
const browser = await pw.chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
await page.goto(pathToFileURL(path.resolve(file)).href);
for (let k = 0; k < 120 && !(await page.evaluate((n) => !!(window.__timelines && window.__timelines[n]), name)); k++) await page.waitForTimeout(250);
await page.evaluate(() => document.fonts.ready);
let total = 0;
for (const t of times) {
  const res = await page.evaluate(({ n, t }) => {
    const tl = window.__timelines[n]; tl.pause(t);
    const out = [];
    const effOp = (el) => { let o = 1; for (let e = el; e && e.nodeType === 1; e = e.parentElement) { const cs = getComputedStyle(e); if (cs.display === 'none' || cs.visibility === 'hidden') return 0; o *= parseFloat(cs.opacity); if (e.hasAttribute('data-noaudit')) return 0; } return o; };
    const all = [...document.querySelectorAll('#root *')].filter(e => !['svg', 'path', 'polygon', 'circle', 'line', 'rect', 'g', 'i', 'b', 'SCRIPT'].includes(e.tagName) && !e.classList.contains('sbg') && !e.classList.contains('glow'));
    const vis = all.map(e => ({ e, r: e.getBoundingClientRect(), o: effOp(e) })).filter(x => x.o > 0.15 && x.r.width > 2 && x.r.height > 2 && !(x.r.width >= 1900 && x.r.height >= 1000));
    // text leaves: elements with their own non-empty text node
    const hasText = (e) => [...e.childNodes].some(c => c.nodeType === 3 && c.textContent.trim().length);
    const texts = vis.filter(x => hasText(x.e));
    // (1) centre of everything visible (shapes from svg paths too)
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    const shapes = [...document.querySelectorAll('#root path, #root polygon')].map(e => ({ e, r: e.getBoundingClientRect(), o: effOp(e) })).filter(x => x.o > 0.15 && (x.r.width > 2 || x.r.height > 2));
    for (const x of vis.concat(shapes)) { if (x.e.closest('[data-nocentre]')) continue; x0 = Math.min(x0, x.r.left); x1 = Math.max(x1, x.r.right); y0 = Math.min(y0, x.r.top); y1 = Math.max(y1, x.r.bottom); }
    out.unshift(`bounds x ${Math.round(x0)}..${Math.round(x1)} y ${Math.round(y0)}..${Math.round(y1)}, ${vis.length} visible, ${texts.length} texts`);
    if (x1 > x0) {
      const l = x0, r = 1920 - x1;
      const tm = y0, bm = 1080 - y1;
      if (Math.abs(tm - bm) > 70) out.push(`VCENTRE content y ${Math.round(y0)}..${Math.round(y1)}: top margin ${Math.round(tm)} vs bottom ${Math.round(bm)}`);
      if (Math.abs(l - r) > 24) out.push(`CENTRE  content x ${Math.round(x0)}..${Math.round(x1)}: left margin ${Math.round(l)} vs right ${Math.round(r)} (off by ${Math.round((l - r) / 2)} px)`);
    }
    // (2) declared groups
    for (const g of document.querySelectorAll('[data-center]')) {
      if (effOp(g) < 0.15) continue;
      const gr = g.getBoundingClientRect(); const kids = [...g.querySelectorAll(g.getAttribute('data-center') === 'x' ? ':scope > *' : ':scope > *')].map(e => e.getBoundingClientRect()).filter(r => r.width > 0);
      if (!kids.length) continue;
      const kl = Math.min(...kids.map(r => r.left)), kr = Math.max(...kids.map(r => r.right));
      const off = ((kl - gr.left) - (gr.right - kr)) / 2;
      if (Math.abs(off) > 6) out.push(`GROUP   #${g.id || g.className}: content off centre by ${Math.round(off)} px`);
    }
    // (3) overlapping text
    for (let a = 0; a < texts.length; a++) for (let b = a + 1; b < texts.length; b++) {
      const A = texts[a], B = texts[b]; if (A.e.contains(B.e) || B.e.contains(A.e)) continue;
      const ix = Math.min(A.r.right, B.r.right) - Math.max(A.r.left, B.r.left), iy = Math.min(A.r.bottom, B.r.bottom) - Math.max(A.r.top, B.r.top);
      if (ix > 3 && iy > 3) out.push(`OVERLAP "${A.e.textContent.trim().slice(0, 28)}" x "${B.e.textContent.trim().slice(0, 28)}" (${Math.round(ix)}x${Math.round(iy)})`);
    }
    // (4) text spilling out of its container
    for (const x of texts) {
      const box = x.e.parentElement && x.e.parentElement.closest('.pill,.box,.chip2,.card2,.fld,.chipd,.rchip,.win,.panel,.chip,[data-box]');
      if (!box) continue; const br = box.getBoundingClientRect();
      // measure the text itself (range), not the element box
      const rg = document.createRange(); rg.selectNodeContents(x.e); const tr = rg.getBoundingClientRect();
      if (tr.left < br.left - 1 || tr.right > br.right + 1 || tr.top < br.top - 1 || tr.bottom > br.bottom + 1)
        out.push(`SPILL   "${x.e.textContent.trim().slice(0, 30)}" outside its box by ${Math.round(Math.max(br.left - tr.left, tr.right - br.right, br.top - tr.top, tr.bottom - br.bottom))} px`);
    }
    // (5) off canvas
    for (const x of vis.concat(shapes)) {
      if (x.e.closest('[data-offcanvas]')) continue;
      const r = x.r; if (r.left < -2 || r.top < -2 || r.right > 1922 || r.bottom > 1082) out.push(`EDGE    <${x.e.tagName.toLowerCase()} id=${x.e.id}> ${Math.round(r.left)},${Math.round(r.top)}..${Math.round(r.right)},${Math.round(r.bottom)}`);
    }
    return [...new Set(out)];
  }, { n: name, t });
  total += res.length - 1;
  console.log(`t=${t.toFixed(2)}  ${res[0]}${res.length > 1 ? '' : '  ok'}`); for (const l of res.slice(1)) console.log('   ' + l);
}
console.log(total ? `AUDIT: ${total} issue(s)` : 'AUDIT: clean');
await browser.close();
