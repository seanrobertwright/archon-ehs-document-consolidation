// Measures the master map's parts (in its own 1920x1080 coordinates) at its finished frame, for the hub's hotspots.
// node hotspots.mjs <present/02-map.html> '<json {key: [ids...]}>'  -> prints {key: [x0,y0,x1,y1]} (union of the ids)
import { createRequire } from 'module'; import path from 'path'; import { pathToFileURL } from 'url';
const require = createRequire(import.meta.url);
import pw from './pwload.mjs';
const [, , file, spec] = process.argv;
const b = await pw.chromium.launch(); const p = await b.newPage({ viewport: { width: 1920, height: 1080 } });
await p.goto(pathToFileURL(path.resolve(file)).href + '#still');
for (let k = 0; k < 80 && !(await p.evaluate(() => !!window.__timelines && Object.keys(window.__timelines).length)); k++) await p.waitForTimeout(250);
await p.waitForTimeout(600);
const out = await p.evaluate((spec) => {
  const st = document.getElementById('stage'); const sr = st.getBoundingClientRect(); const sc = sr.width / 1920;
  const res = {};
  for (const [key, ids] of Object.entries(spec)) {
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9, n = 0;
    for (const id of ids) {
      const el = document.getElementById(id); if (!el) continue;
      const r = el.getBoundingClientRect(); if (r.width < 1 && r.height < 1) continue; n++;
      x0 = Math.min(x0, (r.left - sr.left) / sc); y0 = Math.min(y0, (r.top - sr.top) / sc);
      x1 = Math.max(x1, (r.right - sr.left) / sc); y1 = Math.max(y1, (r.bottom - sr.top) / sc);
    }
    res[key] = n ? [x0, y0, x1, y1].map(v => Math.round(v)) : null;
  }
  return res;
}, JSON.parse(spec));
console.log(JSON.stringify(out));
await b.close();
