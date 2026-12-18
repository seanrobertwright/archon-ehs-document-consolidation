// Screenshots the presenter view CONNECTED to a main window playing an animation (what the speaker sees), plus the
// main window: node show_shot.mjs http://127.0.0.1:8917/ <name> <out-prefix>   -> <out-prefix>-presenter.png, -main.png
import path from 'path';
import pw from './pwload.mjs';
const [, , base, name, prefix] = process.argv;
const b = await pw.chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1920, height: 1080 } });
const errs = [];
const pres = await ctx.newPage(); pres.on('pageerror', e => errs.push('presenter: ' + e.message)); await pres.goto(base + 'presenter.html');
const main = await ctx.newPage(); main.on('pageerror', e => errs.push('main: ' + e.message)); await main.goto(base + name + '.html');
await main.waitForTimeout(4000);
await pres.screenshot({ path: path.resolve(prefix + '-presenter.png') }); await main.screenshot({ path: path.resolve(prefix + '-main.png') });
await b.close(); console.log(errs.length ? 'errors: ' + errs.join(' | ') : `shots: ${prefix}-presenter.png, ${prefix}-main.png`);
