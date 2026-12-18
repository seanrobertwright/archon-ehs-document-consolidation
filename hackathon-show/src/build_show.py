"""Builds the presenting pages from ORDER.txt, show.json and (optionally) outline.md. Run after any animation build:
    python src/build_show.py
Writes:
  present/index.html      HOME (main window). Either a map animation whose parts are clickable (show.json "home": {"map": ...})
                          or the grid. A map home has the agenda bar at the bottom (one pill per part, each listing its
                          animations); the grid home groups its cards by part.
  present/all.html        the grid of every animation, grouped by part (G from the home page).
  present/presenter.html  the presenter view (second window): the outline's beats with their animations and notes, the
                          current animation and step, and buttons; it drives the main window over a BroadcastChannel.
ORDER.txt, one animation per line, in presenting order:   name | Part | when       (when is optional, e.g. 9:04)
show.json:  {"title": "...", "home": "grid"}   or   {"title": "...", "home": {"map": "02-map", "hotspots": [
              {"ids": ["ntriage", "ntriageL"], "open": "16-triage", "tip": "Triage"}, ...]}}
outline.md (optional): "## Part" headings, then "### [time] Beat title" blocks with optional lines
  **Animations:** 03-a, 04-b      **Say:** (bullets follow)      **Screen:** ...
  A beat without an Animations line gets the animations whose ORDER "when" equals the beat's time."""
import html, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); PRES = os.path.join(ROOT, "present")
CH = "explainer-present"


def esc(s): return html.escape(str(s), quote=True)


# ---------------------------------------------------------------- order and metadata
order = []
for l in open(os.path.join(ROOT, "ORDER.txt"), encoding="utf-8"):
    if not l.strip() or l.lstrip().startswith("#"): continue
    bits = [b.strip() for b in l.split("|")]
    name = bits[0].split()[0]
    mp = os.path.join(ROOT, "proj", name, "anim.json")
    if not os.path.exists(mp): print("not built yet, skipped:", name); continue
    meta = json.load(open(mp, encoding="utf-8"))
    part = bits[1] if len(bits) > 1 and bits[1] else (meta.get("part") or "Animations")
    when = bits[2] if len(bits) > 2 else (meta.get("when") or "")
    order.append(dict(name=name, part=part, when=when, title=meta["title"], steps=len(meta["beats"]) - 1, dur=round(meta["dur"])))
A = {a["name"]: a for a in order}
show = json.load(open(os.path.join(ROOT, "show.json"), encoding="utf-8")) if os.path.exists(os.path.join(ROOT, "show.json")) else {}
TITLE = show.get("title", "Animations")
parts = []
for a in order:
    if a["part"] not in parts: parts.append(a["part"])

# ---------------------------------------------------------------- outline -> beats (presenter)
beats = []
op = os.path.join(ROOT, show.get("outline", "outline.md"))
if os.path.exists(op):
    md = open(op, encoding="utf-8").read(); part = ""
    for blk in re.split(r"\n(?=#{2,3} )", "\n" + md):
        blk = blk.strip("\n")
        if not blk: continue
        h = blk.split("\n", 1)[0]
        if h.startswith("## "): part = h[3:].strip(); continue
        if not h.startswith("### "): continue
        m = re.match(r"### (?:(\d{1,2}:\d\d)\s+)?(.+)", h); time_, title = (m.group(1) or ""), m.group(2).strip()
        body = blk.split("\n", 1)[1] if "\n" in blk else ""
        field = lambda k: (re.search(r"\*\*" + k + r":\*\*\s*(.+)", body) or [None, ""])[1].strip()
        say = []
        sm = re.search(r"\*\*Say[^*]*\*\*:?\s*(.*?)(?=\n\*\*[A-Z][^*]*:\*\*|\Z)", body, re.S)
        if sm:
            say = [re.sub(r"^\s*-\s*", "", x).rstrip() for x in re.split(r"\n(?=\s*- )", sm.group(1).strip()) if x.strip()]
            say = [re.sub(r"\n(?!\s*\d+\.)", " ", s) for s in say]
        an = field("Animations")
        anims = [x.strip() for x in an.split(",") if x.strip() in A] if an else [a["name"] for a in order if time_ and a["when"] == time_]
        beats.append(dict(time=time_, title=title, part=part, say=say, screen=field("Screen"), they=field("They do"), anims=anims))
if not beats:   # no outline: one beat per animation
    beats = [dict(time=a["when"], title=a["title"], part=a["part"], say=[], screen="", they="", anims=[a["name"]]) for a in order]
unplaced = [a["name"] for a in order if not any(a["name"] in b["anims"] for b in beats)]
if unplaced:   # never lose an animation from the presenter: each gets its own beat at the end
    print("note: not in any outline beat, added as their own beats:", unplaced)
    beats += [dict(time=A[n]["when"], title=A[n]["title"], part=A[n]["part"], say=[], screen="", they="", anims=[n]) for n in unplaced]

FONTS = ("@font-face{font-family:Inter;src:url(fonts/inter-500.woff2) format('woff2');font-weight:500}"
         "@font-face{font-family:Inter;src:url(fonts/inter-700.woff2) format('woff2');font-weight:700}")

# ---------------------------------------------------------------- agenda bar (on the map home; the grid groups by part itself)
AG_H = 58
pw_ = [max(140, len(p) * 11 + 70) for p in parts]
gap = 14; total = sum(pw_) + gap * (len(parts) - 1); px = (1920 - total) / 2
pills, pops = [], []
for gi, (p, w) in enumerate(zip(parts, pw_)):
    names = [a["name"] for a in order if a["part"] == p]
    t0 = A[names[0]]["when"] if names else ""
    pills.append(f'<button class="pill" data-g="{gi}" style="left:{px:.0f}px;width:{w}px"><span class="n">{gi + 1}</span>{esc(p)}<span class="w">{esc(t0)}</span></button>')
    rows = "".join(f'<a class="row" href="{n}.html"><span class="w">{esc(A[n]["when"])}</span>{esc(A[n]["title"])}</a>' for n in names)
    pops.append(f'<div class="pop" id="pop{gi}" style="left:{max(20, min(1920 - 480, px + w / 2 - 240)):.0f}px"><div class="gh">{esc(p)}</div>{rows}</div>')
    px += w + gap
AGENDA_CSS = f"""
.agenda{{position:absolute;left:0;top:{1080 - AG_H}px;width:1920px;height:{AG_H}px}}
.pill{{position:absolute;top:8px;height:40px;border-radius:20px;border:1px solid rgba(148,163,184,.28);background:#0E1525;color:#E2E8F0;font:700 17px Inter;
  display:flex;align-items:center;justify-content:center;gap:9px;cursor:pointer}}
.pill:hover,.pill.open{{border-color:#60A5FA;background:#13203A}} .pill .n{{font:700 12px Inter;color:#5B6B86}} .pill .w{{font:600 13px Inter;color:#60A5FA}}
.pop{{position:absolute;bottom:{AG_H + 6}px;width:480px;padding:14px 16px 10px;border-radius:14px;background:rgba(14,21,37,.97);border:1px solid rgba(96,165,250,.45);
  box-shadow:0 20px 60px rgba(0,0,0,.6);display:none;z-index:20}} .pop.open{{display:block}}
.gh{{font:700 17px Inter;color:#60A5FA;margin-bottom:6px}}
.row{{display:flex;align-items:center;gap:10px;height:32px;padding:0 8px;margin-left:-8px;border-radius:7px;color:#E2E8F0;text-decoration:none;font:500 17px Inter;white-space:nowrap;overflow:hidden}}
.row:hover{{background:rgba(96,165,250,.14)}} .row .w{{font:700 13px Inter;color:#5B6B86;min-width:40px}}"""
AGENDA_JS = """var openG=-1;function pop(g){document.querySelectorAll('.pop').forEach(function(p,j){p.classList.toggle('open',j===g)});document.querySelectorAll('.pill').forEach(function(p,j){p.classList.toggle('open',j===g)});openG=g;}
document.querySelectorAll('.pill').forEach(function(p){p.addEventListener('click',function(e){e.stopPropagation();var g=+p.dataset.g;pop(openG===g?-1:g);});});
addEventListener('click',function(e){if(!e.target.closest('.pop'))pop(-1);});
addEventListener('keydown',function(e){var k=e.key;if(k>='1'&&k<='9'&&+k<=document.querySelectorAll('.pill').length){var g=+k-1;pop(openG===g?-1:g);}else if(k==='Escape')pop(-1);else if(k==='g'||k==='G')location.href='all.html';});"""
BC_JS = """var bc=null;try{bc=new BroadcastChannel('%s');}catch(e){}
function send(){if(bc)bc.postMessage({type:'state',name:'map',title:'Home'});}
function motion(){if(bc)bc.postMessage({type:'ambient'});}
if(bc)bc.onmessage=function(m){var d=m.data||{};if(d.type==='open')location.href=d.name+'.html';else if(d.type==='hello')send();
  else if(d.type==='ambient-state'){var mb=document.getElementById('mot');if(mb)mb.textContent='Motion: '+(d.on?'On':'Off');}};
send();""" % CH

# ---------------------------------------------------------------- grid (all.html; also HOME when there is no map)
def grid_page(is_home):
    cards = []
    for p in parts:
        cards.append(f'<h2>{esc(p)}</h2><div class="grid">')
        for a in [a for a in order if a["part"] == p]:
            th = os.path.exists(os.path.join(PRES, "thumbs", a["name"] + ".jpg"))
            img = f'<img src="thumbs/{a["name"]}.jpg">' if th else '<div class="noimg"></div>'
            cards.append(f'<a class="card" href="{a["name"]}.html">{img}<div class="t"><span class="w">{esc(a["when"])}</span>{esc(a["title"])}</div>'
                         f'<div class="m">{a["steps"]} steps</div></a>')
        cards.append("</div>")
    back = "" if is_home else '<a class="back" href="index.html">Home (M)</a>'
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{esc(TITLE)}</title><style>{FONTS}
body{{margin:0;background:#07090F;color:#F5F7FB;font-family:Inter,sans-serif;padding:36px 48px 90px}}
h1{{font-size:30px;margin:0 0 6px}} .sub{{color:#93A1B8;font-size:15px;margin-bottom:12px}}
h2{{font-size:18px;color:#60A5FA;margin:28px 0 12px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px}}
.card{{display:block;background:#0E1525;border:2px solid rgba(148,163,184,.18);border-radius:14px;overflow:hidden;color:inherit;text-decoration:none}}
.card img,.noimg{{display:block;width:100%;aspect-ratio:16/9;object-fit:cover;background:#0b1220}}
.card .t{{padding:10px 14px 2px;font-weight:700;font-size:16px}} .card .w{{color:#60A5FA;margin-right:8px}}
.card .m{{padding:0 14px 12px;color:#5B6B86;font-size:13px}} .card.sel{{border-color:#60A5FA;box-shadow:0 0 0 3px rgba(96,165,250,.35)}}
.back{{position:fixed;right:40px;top:30px;font:700 15px Inter;color:#E2E8F0;background:#13203A;border:1px solid rgba(96,165,250,.5);border-radius:9px;padding:9px 14px;text-decoration:none;z-index:5}}
kbd{{font:600 12px monospace;background:#1e293b;border-radius:4px;padding:1px 6px}}
</style></head><body><h1>{esc(TITLE)}</h1>{back}
<div class="sub">Click one to open it. Each step pauses at its end: <kbd>Space</kbd> plays the next. <kbd>M</kbd> comes back here.</div>
{''.join(cards)}
<script>
var cs=[...document.querySelectorAll('.card')],i=0;try{{i=+sessionStorage.getItem('sel')||0}}catch(e){{}}
function sel(k){{if(!cs.length)return;i=(k+cs.length)%cs.length;cs.forEach(function(c,j){{c.classList.toggle('sel',j===i)}});cs[i].scrollIntoView({{block:'nearest'}});try{{sessionStorage.setItem('sel',i)}}catch(e){{}}}}
addEventListener('keydown',function(e){{if(e.key==='ArrowRight'||e.key==='ArrowDown'){{e.preventDefault();sel(i+1)}}else if(e.key==='ArrowLeft'||e.key==='ArrowUp'){{e.preventDefault();sel(i-1)}}else if(e.key==='Enter'){{location.href=cs[i].getAttribute('href')}}{'' if is_home else "else if(e.key==='m'||e.key==='M'||e.key==='Escape'){location.href='index.html'}"}}});
{BC_JS}
sel(i);
</script></body></html>"""


open(os.path.join(PRES, "all.html"), "w", encoding="utf-8").write(grid_page(False))

# ---------------------------------------------------------------- HOME
home_cfg = show.get("home", "grid")
if isinstance(home_cfg, dict) and home_cfg.get("map") in A:
    MAP = home_cfg["map"]; HOT = home_cfg.get("hotspots", [])
    spec = json.dumps({str(k): h["ids"] for k, h in enumerate(HOT)})
    r = subprocess.run(["node", os.path.join(HERE, "hotspots.mjs"), os.path.join(PRES, MAP + ".html"), spec], capture_output=True, text=True)
    try: rects = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception: print("hotspots failed:", r.stdout[-500:], r.stderr[-500:]); rects = {}
    S = 0.925; MW, MH = round(1920 * S), round(1080 * S); MX = (1920 - MW) // 2; MY = 4
    hs = []
    for k, h in enumerate(HOT):
        rc = rects.get(str(k))
        if not rc: print("WARNING: hotspot ids not found on the map:", h["ids"]); continue
        x0, y0, x1, y1 = rc; pad = 10
        hs.append(f'<a class="hs" draggable="false" href="{h["open"]}.html" style="left:{(x0 - pad) * S:.0f}px;top:{(y0 - pad) * S:.0f}px;width:{(x1 - x0 + 2 * pad) * S:.0f}px;'
                  f'height:{(y1 - y0 + 2 * pad) * S:.0f}px"><span class="tip">{esc(h.get("tip", A.get(h["open"], {}).get("title", "")))}</span></a>')
    live = "#live" if home_cfg.get("motion") else "#still"
    motion_btn = '<button id="mot" style="width:auto;padding:0 12px" onclick="motion()">Motion: Off</button>' if home_cfg.get("motion") else ""
    home = f"""<!doctype html><html><head><meta charset="utf-8"><title>{esc(TITLE)}</title><style>{FONTS}
html,body{{margin:0;width:100%;height:100%;overflow:hidden;background:#05070c;font-family:Inter,sans-serif}}
#stage{{position:fixed;left:0;top:0;width:1920px;height:1080px;transform-origin:0 0;background:#07090F;overflow:hidden}}
#mapbox{{position:absolute;left:{MX}px;top:{MY}px;width:{MW}px;height:{MH}px;overflow:hidden;cursor:grab;border-radius:12px}}
#mapbox.drag{{cursor:grabbing}} #mz{{position:absolute;left:0;top:0;width:{MW}px;height:{MH}px;transform-origin:0 0}}
iframe{{position:absolute;left:0;top:0;width:1920px;height:1080px;border:0;transform:scale({S});transform-origin:0 0;pointer-events:none}}
#zoomui{{position:absolute;left:{MX + 12}px;top:{MY + 10}px;display:flex;gap:6px;z-index:8}}
#zoomui button{{font:700 16px Inter;width:34px;height:30px;border-radius:8px;border:1px solid rgba(148,163,184,.35);background:rgba(14,21,37,.85);color:#E2E8F0;cursor:pointer}}
#zoomui span{{font:600 13px Inter;color:rgba(148,163,184,.7);align-self:center;margin-left:4px}}
.hs{{position:absolute;border-radius:calc(18px * var(--iz,1));border:calc(2px * var(--iz,1)) solid transparent;transition:border-color .15s,background .15s,box-shadow .15s;z-index:5}}
.hs:hover{{border-color:rgba(96,165,250,.85);background:rgba(96,165,250,.08);box-shadow:0 0 24px rgba(96,165,250,.35)}}
.tip{{position:absolute;left:50%;bottom:calc(100% + 8px * var(--iz,1));transform:translateX(-50%) scale(var(--iz,1));transform-origin:50% 100%;white-space:nowrap;background:#0E1525;border:1px solid rgba(96,165,250,.6);
  color:#E2E8F0;font:600 18px Inter;padding:7px 12px;border-radius:9px;opacity:0;pointer-events:none;transition:opacity .15s}}
.hs:hover .tip{{opacity:1}}
.hint{{position:absolute;right:26px;top:{MY + 4}px;font:500 14px Inter;color:rgba(148,163,184,.55)}}
{AGENDA_CSS}
</style></head><body><div id="stage">
<div id="mapbox"><div id="mz"><iframe src="{MAP}.html{live}" tabindex="-1"></iframe>
{''.join(hs)}</div></div>
<div id="zoomui"><button onclick="zoomBy(1.3)">+</button><button onclick="zoomBy(1/1.3)">-</button><button onclick="reset()">0</button>{motion_btn}<span id="zl">Scroll to zoom, drag to move</span></div>
<div class="hint">Click any part. G: every animation</div>
<div class="agenda">{''.join(pills)}</div>{''.join(pops)}</div>
<script>
var st=document.getElementById('stage');function fit(){{var s=Math.min(innerWidth/1920,innerHeight/1080);st.style.transform='translate('+((innerWidth-1920*s)/2)+'px,'+((innerHeight-1080*s)/2)+'px) scale('+s+')';}}
addEventListener('resize',fit);fit();
var box=document.getElementById('mapbox'),mz=document.getElementById('mz'),BW={MW},BH={MH},z=1,tx=0,ty=0,drag=null,moved=false;
function sc(){{return st.getBoundingClientRect().width/1920;}}
function apply(){{tx=Math.min(0,Math.max(BW*(1-z),tx));ty=Math.min(0,Math.max(BH*(1-z),ty));mz.style.transform='translate('+tx+'px,'+ty+'px) scale('+z+')';mz.style.setProperty('--iz',1/z);
  document.getElementById('zl').textContent=z>1.01?Math.round(z*100)+'%  (0 to reset)':'Scroll to zoom, drag to move';}}
function zoomAt(nz,cx,cy){{nz=Math.max(1,Math.min(4,nz));tx=cx-(cx-tx)*nz/z;ty=cy-(cy-ty)*nz/z;z=nz;apply();}}
function zoomBy(f){{zoomAt(z*f,BW/2,BH/2);}}
function reset(){{z=1;tx=0;ty=0;apply();}}
function local(e){{var r=box.getBoundingClientRect(),k=sc();return [(e.clientX-r.left)/k,(e.clientY-r.top)/k];}}
box.addEventListener('wheel',function(e){{e.preventDefault();var p=local(e);zoomAt(z*Math.exp(-e.deltaY*0.0018),p[0],p[1]);}},{{passive:false}});
box.addEventListener('mousedown',function(e){{if(e.button!==0)return;var p=local(e);drag={{x:p[0],y:p[1],tx:tx,ty:ty}};moved=false;}});
addEventListener('mousemove',function(e){{if(!drag)return;var p=local(e),dx=p[0]-drag.x,dy=p[1]-drag.y;if(!moved&&Math.hypot(dx,dy)<6)return;moved=true;box.classList.add('drag');tx=drag.tx+dx;ty=drag.ty+dy;apply();}});
addEventListener('mouseup',function(){{drag=null;box.classList.remove('drag');}});
box.addEventListener('click',function(e){{if(moved){{e.preventDefault();e.stopPropagation();moved=false;}}}},true);
box.addEventListener('dblclick',function(e){{e.preventDefault();reset();}});
addEventListener('keydown',function(e){{var k=e.key;if(k==='+'||k==='=')zoomBy(1.3);else if(k==='-'||k==='_')zoomBy(1/1.3);else if(k==='0')reset();else if(k==='f'||k==='F')motion();}});
{AGENDA_JS}
{BC_JS}
</script></body></html>"""
    home_kind = f"map {MAP}, {len(hs)} hotspots"
else:
    home = grid_page(True); home_kind = "grid"
open(os.path.join(PRES, "index.html"), "w", encoding="utf-8").write(home)

# ---------------------------------------------------------------- PRESENTER
data = dict(beats=beats, anims={n: dict(title=a["title"], steps=a["steps"], when=a["when"]) for n, a in A.items()})
presenter = """<!doctype html><html><head><meta charset="utf-8"><title>Presenter: __TITLE__</title><style>__FONTS__
*{box-sizing:border-box} body{margin:0;background:#07090F;color:#E2E8F0;font-family:Inter,sans-serif;height:100vh;display:flex;flex-direction:column}
#bar{display:flex;align-items:center;gap:12px;padding:12px 18px;background:#0E1525;border-bottom:1px solid rgba(148,163,184,.18)}
#now{flex:1;font:700 20px Inter} #now small{font:500 15px Inter;color:#93A1B8;margin-left:10px}
button{font:700 15px Inter;color:#E2E8F0;background:#13203A;border:1px solid rgba(96,165,250,.5);border-radius:9px;padding:9px 14px;cursor:pointer}
button:hover{background:#1B2E52} button.pz{border-color:#FBBF24;color:#FDE68A}
#main{flex:1;display:flex;min-height:0}
#list{width:36%;overflow:auto;padding:10px 12px;border-right:1px solid rgba(148,163,184,.14)}
.ph{font:700 14px Inter;color:#60A5FA;margin:16px 6px 6px;letter-spacing:.04em;text-transform:uppercase}
.beat{padding:8px 10px;border-radius:10px;cursor:pointer;margin-bottom:2px} .beat:hover{background:#0E1525}
.beat.sel{background:#13203A;outline:1px solid rgba(96,165,250,.5)} .beat.cur{outline:2px solid #4ADE80}
.bt{font:600 16px Inter} .bt b{color:#60A5FA;margin-right:8px;font-weight:700}
.chips{margin-top:6px;display:flex;flex-wrap:wrap;gap:6px}
.chip{font:600 13px Inter;padding:4px 9px;border-radius:7px;background:#0b1527;border:1px solid rgba(148,163,184,.3);cursor:pointer}
.chip:hover{border-color:#60A5FA} .chip.on{background:#10251a;border-color:#4ADE80;color:#BBF7D0}
.none{font:500 13px Inter;color:#5B6B86;margin-top:4px}
#detail{flex:1;overflow:auto;padding:22px 28px}
#dt{font:700 28px Inter;margin-bottom:6px} #dt b{color:#60A5FA;margin-right:10px}
.lab{font:700 13px Inter;color:#93A1B8;text-transform:uppercase;letter-spacing:.06em;margin:18px 0 6px}
#say li{font:500 19px/1.5 Inter;margin-bottom:8px} #say code,#screen code{font-family:monospace;background:#1e293b;padding:1px 5px;border-radius:4px}
#screen,#they{font:500 16px/1.5 Inter;color:#cbd5e1}
#anims{display:flex;flex-wrap:wrap;gap:10px}
.big{padding:10px 14px;border-radius:12px;background:#0E1525;border:1px solid rgba(148,163,184,.3);cursor:pointer;font:700 16px Inter}
.big small{display:block;font:500 13px Inter;color:#93A1B8;margin-top:3px} .big:hover{border-color:#60A5FA} .big.on{border-color:#4ADE80;background:#10251a}
#next{margin-top:22px;padding:12px 14px;border-radius:12px;border:1px dashed rgba(148,163,184,.35);font:500 16px Inter;color:#93A1B8}
#keys{font:500 13px Inter;color:#5B6B86;padding:8px 18px;border-top:1px solid rgba(148,163,184,.12)}
#warn{display:none;background:#3a1e12;color:#FDBA74;font:600 14px Inter;padding:8px 18px}
</style></head><body>
<div id="warn">Not connected to the main window yet. Open the main window (index.html) in the same browser; this view connects by itself.</div>
<div id="bar"><div id="now">Waiting for the main window</div>
<button onclick="send({type:'map'})">Home (M)</button><button id="pzb" onclick="send({type:'toggle'})">Space</button>
<button onclick="send({type:'back'})">Step back</button><button onclick="send({type:'fwd'})">Next step</button><button onclick="step(-1)">Previous animation</button><button onclick="step(1)">Next animation</button></div>
<div id="main"><div id="list"></div><div id="detail"></div></div>
<div id="keys">Space: play the next step (or freeze / resume mid-step). Right / PageDown: next step. Left / PageUp: step back. N / P: next or previous animation. M: home. Up / Down: browse beats. Enter: open the selected beat's animation.</div>
<script>
var lastScrolled=-1, D=__DATA__, B=D.beats, AN=D.anims, bc=new BroadcastChannel('__CH__'), cur=null, sel=0, paused=false, connected=false;
var seq=[]; B.forEach(function(b){b.anims.forEach(function(a){ if(seq.indexOf(a)<0) seq.push(a); });});
function send(m){ bc.postMessage(m); }
function openAnim(n){ send({type:'open',name:n}); }
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;');}
function fmt(s){return esc(s).replace(/\\n\\s*/g,'<br>&nbsp;&nbsp;&nbsp;').replace(/\\*\\*(.+?)\\*\\*/g,'<b>$1</b>').replace(/`([^`]+)`/g,'<code>$1</code>');}
function beatOf(n){ for(var k=0;k<B.length;k++) if(B[k].anims.indexOf(n)>=0) return k; return -1; }
function list(){
  var h='', part=''; B.forEach(function(b,k){
    if(b.part!==part){part=b.part;h+='<div class="ph">'+esc(part)+'</div>';}
    h+='<div class="beat'+(k===sel?' sel':'')+(cur&&b.anims.indexOf(cur)>=0?' cur':'')+'" onclick="pick('+k+')"><div class="bt">'+(b.time?'<b>'+b.time+'</b>':'')+esc(b.title)+'</div>';
    if(b.anims.length){ h+='<div class="chips">'+b.anims.map(function(a){return '<span class="chip'+(a===cur?' on':'')+'" onclick="event.stopPropagation();openAnim(\\''+a+'\\')">'+esc(AN[a].title)+'</span>';}).join('')+'</div>'; }
    else if(b.screen) h+='<div class="none">No animation: '+fmt(b.screen.slice(0,90))+'</div>';
    h+='</div>'; });
  document.getElementById('list').innerHTML=h;
  var el=document.querySelector('.beat.sel'); if(el && sel!==lastScrolled){ el.scrollIntoView({block:'nearest'}); lastScrolled=sel; }
}
function detail(){
  var b=B[sel]; var h='<div id="dt">'+(b.time?'<b>'+b.time+'</b>':'')+esc(b.title)+'</div>';
  h+='<div class="lab">Animations</div>'+(b.anims.length?'<div id="anims">'+b.anims.map(function(a){return '<div class="big'+(a===cur?' on':'')+'" onclick="openAnim(\\''+a+'\\')">'+esc(AN[a].title)+'<small>'+AN[a].steps+(AN[a].steps===1?' step':' steps')+'</small></div>';}).join('')+'</div>':'<div id="screen">None for this beat.</div>');
  if(b.say.length) h+='<div class="lab">Say</div><ul id="say">'+b.say.map(function(s){return '<li>'+fmt(s)+'</li>';}).join('')+'</ul>';
  if(b.screen) h+='<div class="lab">Screen</div><div id="screen">'+fmt(b.screen)+'</div>';
  if(b.they) h+='<div class="lab">They do</div><div id="they">'+fmt(b.they)+'</div>';
  for(var k=sel+1;k<B.length;k++){ if(B[k].anims.length){ h+='<div id="next">Next beat with an animation: <b>'+(B[k].time?B[k].time+' ':'')+esc(B[k].title)+'</b>, '+esc(AN[B[k].anims[0]].title)+'</div>'; break; } }
  document.getElementById('detail').innerHTML=h;
}
function pick(k){ sel=k; list(); detail(); }
function step(d){ var i=seq.indexOf(cur); if(i<0){ for(var k=sel;k>=0&&k<B.length;k+=(d>0?1:-1)){ if(B[k].anims.length){ openAnim(B[k].anims[0]); return; } } return; }
  var j=Math.max(0,Math.min(seq.length-1,i+d)); openAnim(seq[j]); }
bc.onmessage=function(m){ var d=m.data||{};
  if(d.type!=='state') return; connected=true; document.getElementById('warn').style.display='none';
  cur=d.name==='map'?null:d.name; paused=!!d.paused;
  document.getElementById('now').innerHTML=d.name==='map'?'Home <small>click a part, or pick a beat here</small>':esc(d.title)+'<small>step '+d.step+' of '+d.steps+(d.paused?' · Frozen':'')+(d.next?' · Next (Space): '+esc(d.next):'')+'</small>';
  var pb=document.getElementById('pzb'); pb.className=paused?'pz':'';
  if(cur && (!B[sel] || B[sel].anims.indexOf(cur)<0)){ var k=beatOf(cur); if(k>=0) sel=k; } list(); detail(); };
addEventListener('keydown',function(e){ if(e.repeat) return; var k=e.key;
  if(k==='ArrowRight'||k==='PageDown'){e.preventDefault();send({type:'fwd'});} else if(k==='ArrowLeft'||k==='PageUp'){e.preventDefault();send({type:'back'});}
  else if(k==='n'||k==='N'){step(1);} else if(k==='p'||k==='P'){step(-1);}
  else if(k===' '){e.preventDefault();send({type:'toggle'});} else if(k==='m'||k==='M'||k==='Escape'){send({type:'map'});}
  else if(k==='ArrowDown'){e.preventDefault();pick(Math.min(B.length-1,sel+1));} else if(k==='ArrowUp'){e.preventDefault();pick(Math.max(0,sel-1));}
  else if(k==='Enter'){ if(B[sel].anims.length) openAnim(B[sel].anims[0]); } });
pick(0); send({type:'hello'}); setTimeout(function(){ if(!connected) document.getElementById('warn').style.display='block'; }, 1500);
</script></body></html>"""
presenter = presenter.replace("__FONTS__", FONTS).replace("__TITLE__", esc(TITLE)).replace("__CH__", CH).replace("__DATA__", json.dumps(data))
open(os.path.join(PRES, "presenter.html"), "w", encoding="utf-8").write(presenter)
print(f"show: home = {home_kind}; {len(order)} animations in {len(parts)} parts; presenter: {len(beats)} beats")
