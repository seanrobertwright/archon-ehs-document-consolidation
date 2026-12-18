// Screenshot any page of the show at 1920x1080: node shot.mjs <url> <out.png> [wait ms]
import path from 'path';
import pw from './pwload.mjs';
const [, , url, out, wait] = process.argv;
const b = await pw.chromium.launch(); const p = await b.newPage({ viewport: { width: 1920, height: 1080 } });
const errs = []; p.on('pageerror', e => errs.push(e.message));
await p.goto(url); await p.waitForTimeout(+(wait || 1500));
await p.screenshot({ path: path.resolve(out) }); await b.close();
console.log(errs.length ? 'errors: ' + errs.join(' | ') : 'shot: ' + out);
