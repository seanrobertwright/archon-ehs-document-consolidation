// Browser check of a candidate's offline dashboard, in a local headless Chrome or Edge.
//
//   node tools/check_dashboard.mjs <candidate-folder> <screenshot-folder>
//
// Opens dashboard/index.html from file:// in a throwaway profile (no network, no server), then
// checks every view renders without script errors; every program filter option, a search and
// every gap status reconcile to the page's own data; and the walkthrough's buttons, picture
// clicks, arrow keys, "Show all", final frame and reduced-motion mode. Screenshots of each
// walkthrough stop go to <screenshot-folder>. Needs Node 22 or later (built-in WebSocket).
// Exits 1 on any failure.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [candidateArg, shotsArg] = process.argv.slice(2);
if (!candidateArg || !shotsArg) {
  console.error("usage: node tools/check_dashboard.mjs <candidate-folder> <screenshot-folder>");
  process.exit(2);
}
const page = resolve(candidateArg, "dashboard", "index.html");
if (!existsSync(page)) {
  console.error(`no dashboard at ${page}`);
  process.exit(2);
}
const shots = resolve(shotsArg);
mkdirSync(shots, { recursive: true });
const browsers = [
  process.env.CHROME_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
].filter(Boolean);
const binary = browsers.find((b) => existsSync(b));
if (!binary) {
  console.error("no Chrome or Edge found; set CHROME_PATH");
  process.exit(2);
}

const profile = mkdtempSync(join(tmpdir(), "ehs-dash-"));
const chrome = spawn(binary, ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
  "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--window-size=1400,1000", "about:blank"], { stdio: "ignore" });
let failures = 0;
const ok = (label, cond, detail = "") => {
  console.log(`${cond ? "ok  " : "FAIL"} ${label}${!cond && detail ? `: ${detail}` : ""}`);
  if (!cond) failures++;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

try {
  let port;
  for (let i = 0; i < 100 && !port; i++) {
    await sleep(100);
    const f = join(profile, "DevToolsActivePort");
    if (existsSync(f)) port = readFileSync(f, "utf8").split("\n")[0].trim();
  }
  if (!port) throw new Error("browser did not open a DevTools port");
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  let seq = 0;
  const pending = new Map();
  const listeners = [];
  const errors = [];
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) {
      const { res, rej } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? rej(new Error(msg.error.message)) : res(msg.result);
    } else if (msg.method) {
      if (msg.method === "Runtime.exceptionThrown") errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
      if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") errors.push(msg.params.args.map((a) => a.value ?? a.description).join(" "));
      if (msg.method === "Log.entryAdded" && msg.params.entry.level === "error") errors.push(msg.params.entry.text);
      listeners.forEach((l) => l(msg));
    }
  };
  const send = (method, params = {}) => new Promise((res, rej) => { const id = ++seq; pending.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
  const evaluate = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const shot = async (name) => writeFileSync(join(shots, name), Buffer.from((await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true })).data, "base64"));
  const loaded = () => new Promise((r) => { const l = (m) => { if (m.method === "Page.loadEventFired") { listeners.splice(listeners.indexOf(l), 1); r(); } }; listeners.push(l); });
  await Promise.all([send("Page.enable"), send("Runtime.enable"), send("Log.enable")]);
  await send("Emulation.setDeviceMetricsOverride", { width: 1400, height: 1000, deviceScaleFactor: 1, mobile: false });
  const open = async (hash) => { const l = loaded(); await send("Page.navigate", { url: pathToFileURL(page).href + hash }); await l; await sleep(300); };
  const route = async (hash) => { await evaluate(`location.hash=${JSON.stringify(hash)}`); await sleep(400); };

  // ---------- views
  await open("#overview");
  ok("overview renders the totals table", await evaluate(`document.querySelectorAll('main table').length >= 3`));
  await route("#programs");
  const programs = await evaluate(`S.programs.map(p=>p.key)`);
  ok("programs view lists every program", (await evaluate(`document.querySelectorAll('main tbody tr').length`)) === programs.length);

  // ---------- program filters, reconciled to the program's own data
  let combos = 0;
  for (const key of programs) {
    await route("#program/" + encodeURIComponent(key));
    const result = await evaluate(`(async()=>{
      const P=await loadProgram(${JSON.stringify(key)});const docs=P.docs;const bad=[];let n=0;
      const shown=()=>{const m=document.querySelector('main [aria-live]').textContent.match(/^(\\d+) of (\\d+)/);return m?+m[1]:-1;};
      const field={'f-type':d=>[d.type],'f-authority':d=>[d.authority],'f-lifecycle':d=>[d.lifecycle],'f-role':d=>d.roles};
      for(const id of Object.keys(field)){const s=document.getElementById(id);if(!s){bad.push('missing '+id);continue;}
        for(const o of [...s.options]){s.value=o.value;s.dispatchEvent(new Event('change'));n++;
          const want=o.value?docs.filter(d=>field[id](d).includes(o.value)).length:docs.length;
          if(shown()!==want)bad.push(id+'='+o.value+': shown '+shown()+' want '+want);}
        s.value='';s.dispatchEvent(new Event('change'));}
      const first=docs[0];if(first){const q=document.getElementById('f-q');const term=first.title.slice(0,6).toLowerCase();q.value=term;q.dispatchEvent(new Event('input'));n++;
        const want=docs.filter(d=>(d.title+' '+d.sources.join(' ')).toLowerCase().includes(term)).length;if(shown()!==want)bad.push('search '+term);q.value='';q.dispatchEvent(new Event('input'));}
      const t=document.getElementById('f-type'),a=document.getElementById('f-authority');
      if(t.options.length>1&&a.options.length>1){t.value=t.options[1].value;t.dispatchEvent(new Event('change'));a.value=a.options[1].value;a.dispatchEvent(new Event('change'));n++;
        const want=docs.filter(d=>d.type===t.value&&d.authority===a.value).length;if(shown()!==want)bad.push('combined filter');}
      const labelled=[...document.querySelectorAll('main select, main input')].every(e=>document.querySelector('label[for="'+e.id+'"]'));
      if(!labelled)bad.push('unlabelled control');
      return {n,bad};})()`);
    combos += result.n;
    if (result.bad.length) ok(`filters for ${key}`, false, result.bad.join("; "));
  }
  ok(`program filters: ${combos} filter settings across ${programs.length} programs reconcile to the data`, failures === 0);

  // ---------- gap status filter
  await route("#gaps");
  await sleep(500);
  const gapBad = await evaluate(`(()=>{const s=document.getElementById('g-status');const bad=[];const totals={};
    s.value='';s.dispatchEvent(new Event('change'));const all=+document.querySelector('main [aria-live]').textContent.match(/of (\\d+)/)[1];
    let sum=0;for(const o of [...s.options].slice(1)){s.value=o.value;s.dispatchEvent(new Event('change'));
      const n=+document.querySelector('main [aria-live]').textContent.match(/^(\\d+)/)[1];sum+=n;
      const rows=document.querySelectorAll('main tbody tr').length;if(rows!==n)bad.push(o.value+' rows '+rows+' vs '+n);
      const want=(S.status_counts||{})[o.value]||0;if(n!==want)bad.push(o.value+' '+n+' vs summary '+want);}
    if(sum!==all)bad.push('statuses sum '+sum+' vs all '+all);return bad;})()`);
  ok("gap status filter: every status reconciles to the summary counts and to the total", gapBad.length === 0, gapBad.join("; "));

  // ---------- walkthrough, normal motion
  await route("#walkthrough");
  const stages = () => evaluate(`[...document.querySelectorAll('.walk .stage')].map(g=>g.classList.contains('on'))`);
  const dots = () => evaluate(`document.querySelectorAll('.walk circle.dot').length`);
  const status = () => evaluate(`document.querySelector('.walk').previousElementSibling.textContent`);
  ok("walkthrough has four stops", (await stages()).length === 4);
  ok("stop 1 shows only the sources: later stops are not parked on screen", JSON.stringify(await stages()) === "[true,false,false,false]");
  ok("hidden stops are invisible, not dimmed", await evaluate(`getComputedStyle(document.querySelectorAll('.walk .stage')[3]).visibility==='hidden'`));
  await shot("walkthrough-1.png");
  await evaluate(`[...document.querySelectorAll('main button')].find(b=>b.textContent==='Next').click()`);
  await sleep(250);
  const moving = await dots();
  ok("Next button: stop 2 sends one dot per source toward the verified copy", moving > 0, `dots ${moving}`);
  await sleep(1800);
  ok("dots leave once they arrive (nothing hangs around)", (await dots()) === 0);
  await shot("walkthrough-2.png");
  const box = await evaluate(`(()=>{const r=document.querySelector('.walk svg').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await send("Input.dispatchMouseEvent", { type: "mousePressed", x: box.x, y: box.y, button: "left", clickCount: 1 });
  await send("Input.dispatchMouseEvent", { type: "mouseReleased", x: box.x, y: box.y, button: "left", clickCount: 1 });
  await sleep(500);
  ok("clicking the picture advances to stop 3", JSON.stringify(await stages()) === "[true,true,true,false]");
  await shot("walkthrough-3.png");
  await evaluate(`document.querySelector('.walk').parentElement.focus()`);
  await send("Input.dispatchKeyEvent", { type: "keyDown", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39 });
  await send("Input.dispatchKeyEvent", { type: "keyUp", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39 });
  await sleep(500);
  ok("right arrow key advances to the final stop", JSON.stringify(await stages()) === "[true,true,true,true]");
  ok("Next is disabled on the final stop", await evaluate(`[...document.querySelectorAll('main button')].find(b=>b.textContent==='Next').disabled`));
  ok("the live region announces the step", /Step 4 of 4/.test(await status()));
  await shot("walkthrough-4-final.png");
  await send("Input.dispatchKeyEvent", { type: "keyDown", key: "ArrowLeft", code: "ArrowLeft", windowsVirtualKeyCode: 37 });
  await send("Input.dispatchKeyEvent", { type: "keyUp", key: "ArrowLeft", code: "ArrowLeft", windowsVirtualKeyCode: 37 });
  await sleep(300);
  ok("left arrow key goes back one stop", JSON.stringify(await stages()) === "[true,true,true,false]");
  await evaluate(`[...document.querySelectorAll('main button')].find(b=>b.textContent==='Previous').click()`);
  await evaluate(`[...document.querySelectorAll('main button')].find(b=>b.textContent==='Previous').click()`);
  await sleep(300);
  ok("Previous button returns to stop 1, Previous then disabled", JSON.stringify(await stages()) === "[true,false,false,false]"
    && await evaluate(`[...document.querySelectorAll('main button')].find(b=>b.textContent==='Previous').disabled`));
  await evaluate(`[...document.querySelectorAll('main button')].find(b=>b.textContent==='Show all').click()`);
  await sleep(500);
  ok("Show all jumps to the complete final frame", JSON.stringify(await stages()) === "[true,true,true,true]");
  const textOk = await evaluate(`(()=>{const t=document.querySelector('.walk svg').textContent;return !t.includes('\\u2014')&&t.includes('One verified copy');})()`);
  ok("final frame labels are present and carry no em dashes", textOk);
  const overlaps = await evaluate(`(()=>{const r=[...document.querySelectorAll('.walk rect.node')].map(e=>e.getBoundingClientRect());let n=0;
    for(let i=0;i<r.length;i++)for(let j=i+1;j<r.length;j++){const a=r[i],b=r[j];if(a.left<b.right-1&&b.left<a.right-1&&a.top<b.bottom-1&&b.top<a.bottom-1)n++;}
    const svg=document.querySelector('.walk svg').getBoundingClientRect();const out=r.filter(a=>a.left<svg.left||a.right>svg.right||a.top<svg.top||a.bottom>svg.bottom).length;return {n,out};})()`);
  ok("no two cards overlap and every card sits inside the picture", overlaps.n === 0 && overlaps.out === 0, JSON.stringify(overlaps));
  ok("the walkthrough has a table equivalent with one row per stop", (await evaluate(`document.querySelectorAll('main h3 + table tbody tr').length`)) === 4);

  // ---------- walkthrough, reduced motion
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  const reloaded = loaded();
  await send("Page.reload", { ignoreCache: true }); // a hash-only navigation would not reload the page
  await reloaded;
  await sleep(300);
  await evaluate(`[...document.querySelectorAll('main button')].find(b=>b.textContent==='Next').click()`);
  await sleep(150);
  ok("reduced motion: no travelling dots", (await dots()) === 0);
  ok("reduced motion: the stop appears without a transition", await evaluate(`getComputedStyle(document.querySelectorAll('.walk .stage')[1]).transitionDuration.split(',').every(d=>parseFloat(d)===0)`));

  ok("no script errors on any view", errors.length === 0, errors.join(" | "));
  ws.close();
} catch (e) {
  ok("browser session", false, e.message);
} finally {
  chrome.kill();
  await sleep(500);
  try { rmSync(profile, { recursive: true, force: true }); } catch { /* the browser may still hold its profile */ }
}
console.log(`${failures} failures; screenshots in ${shots}`);
process.exit(failures ? 1 : 0);
