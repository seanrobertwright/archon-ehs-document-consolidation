"""Shared kit for explainer animations (one Python file per animation, built with Comp).

One animation = one Comp. It collects HTML parts, CSS, a GSAP timeline (tk) and BEATS (pause points for the
keypress player). comp.main() handles the CLI:
    python NN_name.py                 # write the HyperFrames project + the present page
    python NN_name.py --snap 1,2,3    # + snapshots (proj/<name>/snaps, contact-sheet.jpg)
    python NN_name.py --audit         # + layout audit at every beat (centring, overlap, overflow, off-canvas)
    python NN_name.py --render        # + MP4 to out/<name>.mp4 (high quality)
Layout rule: place by geometry. tw() measures text with the real Inter / JetBrains Mono metrics, row() centres a
group in a span, so nothing is placed by eye."""
import json, math, os, subprocess, sys
from functools import lru_cache

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)
import fac, page  # noqa: E402
from fac import (W, H, BLUE, LBLUE, AMBER, GREEN, RED, PURPLE, INK, INK2, INK3, SURF, SURF2, LINE, ORANGE, LORANGE,  # noqa: F401,E402
                 esc, icon, fin, fout, setp, ft, to, draw, ride, wdot, arrowhead, _rgba)

CORAL = "#F87171"; GOLD = "#F59E0B"; CYAN = "#22D3EE"; SLATE = "#94A3B8"; TEAL = "#2DD4BF"

# ------------------------------------------------------------------ text metrics (real fonts)
TTF = os.path.join(HERE, "ttf")
_FILES = {("Inter", 400): "Inter-Regular.ttf", ("Inter", 500): "Inter-Regular.ttf", ("Inter", 600): "Inter-SemiBold.ttf",
          ("Inter", 700): "Inter-Bold.ttf", ("Inter", 800): "Inter-Bold.ttf",
          ("Mono", 400): "JetBrainsMono-Regular.ttf", ("Mono", 500): "JetBrainsMono-Regular.ttf", ("Mono", 600): "JetBrainsMono-Bold.ttf",
          ("Mono", 700): "JetBrainsMono-Bold.ttf", ("Mono", 800): "JetBrainsMono-Bold.ttf"}


@lru_cache(None)
def _font(fam, w, size):
    from PIL import ImageFont
    return ImageFont.truetype(os.path.join(TTF, _FILES[(fam, w)]), size)


def tw(text, size, weight=700, mono=False):
    """Rendered width in px (Inter or JetBrains Mono), +3% safety for version differences."""
    f = _font("Mono" if mono else "Inter", weight, size)
    return math.ceil(f.getlength(text) * 1.03)


def fit_w(text, size, weight=600, pad=20, border=2, mono=False):
    """Outer width of a box (box-sizing: border-box) that holds one line of text with `pad` px each side."""
    return math.ceil(tw(text, size, weight, mono) / 1.03 + 2 * pad + 2 * border)


def row(widths, x0, x1, gap=None):
    """Centre a group of widths in [x0, x1]. gap=None spreads evenly (equal space between and at the ends' half).
    Returns the left x of each."""
    n = len(widths); tot = sum(widths); span = x1 - x0
    if gap is None:
        gap = (span - tot) / n if n else 0
        x = x0 + gap / 2
    else:
        x = x0 + (span - tot - gap * (n - 1)) / 2
    out = []
    for w in widths: out.append(x); x += w + gap
    return out


def centres(n, cx, step):
    """n centres spaced by step, symmetric around cx."""
    return [cx + (k - (n - 1) / 2) * step for k in range(n)]


# ------------------------------------------------------------------ common CSS
CSS = f"""
.stn{{position:absolute;border-radius:50%;display:flex;align-items:center;justify-content:center;background:{SURF2};border:3px solid currentColor;
  box-shadow:0 0 0 8px rgba(7,9,15,.9),0 0 30px -6px currentColor}}
.pill{{position:absolute;border-radius:12px;background:#0F1A2E;border:2px solid rgba(148,163,184,.45);overflow:hidden;opacity:0;display:flex;align-items:center;justify-content:center}}
.pill .bar{{position:absolute;left:0;top:0;bottom:0;width:100%;transform-origin:0 50%;transform:scaleX(0)}}
.pill .t{{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font:700 24px Inter;color:{INK2};white-space:nowrap}}
.pill .o{{opacity:0;color:{INK}}}
.box{{position:absolute;border-radius:18px;background:rgba(15,23,42,.72);border:2px solid rgba(148,163,184,.22)}}
.card2{{position:absolute;border-radius:24px;background:linear-gradient(180deg,#0E1A33,#0A1224);border:2px solid {_rgba(LBLUE, .5)};box-shadow:0 0 50px -14px {_rgba(BLUE, .6)},0 24px 70px rgba(0,0,0,.5)}}
.chip2{{position:absolute;height:48px;border-radius:12px;padding:0 16px;display:flex;align-items:center;gap:10px;font:600 25px Inter;white-space:nowrap;color:{INK};
  background:#13203A;border:2px solid {_rgba(LBLUE, .55)}}}
.spark{{position:absolute;left:-11px;top:-11px;width:22px;height:22px;border-radius:50%;opacity:0;z-index:60}}
.tag{{position:absolute;font:800 26px 'JetBrains Mono';white-space:nowrap;text-align:center}}
.cap{{position:absolute;font:600 26px Inter;color:{INK2};white-space:nowrap}}
.h1{{position:absolute;font:800 44px Inter;color:{INK};letter-spacing:-0.02em;white-space:nowrap}}
.code{{font-family:'JetBrains Mono',monospace}}
"""


def spark_el(sid, color):
    return (f'<div class="spark" id="{sid}" style="background:{color};box-shadow:0 0 0 6px {_rgba(color, .25)},'
            f'0 0 22px 4px {_rgba(color, .6)}"></div>')


def node(nid, cx, cy, r, ic, col, label=None, lab_dy=None, size=27, op=0, z=10, lab_w=240, sub=None):
    """A station: round node with an icon, label centred under it (or at lab_dy)."""
    ld = r + 12 if lab_dy is None else lab_dy
    h = (f'<div class="stn" id="{nid}" style="left:{cx - r}px;top:{cy - r}px;width:{2 * r}px;height:{2 * r}px;color:{col};opacity:{op};z-index:{z}">'
         f'{icon(ic, round(r * 1.0), col, 1.9)}</div>')
    if label:
        h += (f'<div class="a lbl" id="{nid}L" style="left:{cx - lab_w / 2}px;top:{cy + ld}px;width:{lab_w}px;text-align:center;'
              f'font-size:{size}px;opacity:{op};z-index:{z}">{esc(label)}</div>')
    if sub:
        h += (f'<div class="a sub" id="{nid}S" style="left:{cx - lab_w / 2}px;top:{cy + ld + size + 6}px;width:{lab_w}px;text-align:center;'
              f'font-size:22px;white-space:normal;line-height:1.2;opacity:{op};z-index:{z}">{esc(sub)}</div>')
    return h


def glow_el(gid, cx, cy, r, col, z=8):
    return (f'<div class="glow" id="{gid}" style="left:{cx - r}px;top:{cy - r}px;width:{2 * r}px;height:{2 * r}px;'
            f'background:radial-gradient(circle,{_rgba(col, .5)} 0%,{_rgba(col, .16)} 55%,{_rgba(col, 0)} 72%);z-index:{z}"></div>')


def line_el(pid, d, color, w=4, op=0, dash=None):
    return fac.path_el(pid, d, color, w, dash=dash, op=op)


# ------------------------------------------------------------------ the composition
PLAYER_CSS = """html,body{width:100%;height:100%;margin:0;overflow:hidden;background:#05070c}
#stage{position:fixed;left:0;top:0;width:1920px;height:1080px;transform-origin:0 0}
#hud{position:fixed;right:18px;bottom:14px;font:600 14px Inter,sans-serif;color:rgba(148,163,184,.55);display:none;z-index:9999;letter-spacing:.04em}
#hud b{display:inline-block;width:9px;height:9px;border-radius:50%;margin-left:6px;background:rgba(148,163,184,.25)}
#hud b.on{background:rgba(96,165,250,.9)}
#help{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);background:#0E1525;border:1px solid rgba(148,163,184,.3);border-radius:14px;
  padding:22px 28px;font:500 16px/1.7 Inter,sans-serif;color:#cbd5e1;display:none;z-index:10000}
#fade{position:fixed;inset:0;background:#05070c;opacity:0;pointer-events:none;transition:opacity .4s;z-index:9000}
#pz{position:fixed;right:22px;top:18px;font:600 15px Inter,sans-serif;color:rgba(148,163,184,.6);opacity:0;z-index:9999;letter-spacing:.06em}
#tlx{position:fixed;left:0;right:0;bottom:0;padding:0 20px 10px;background:linear-gradient(to top,rgba(5,7,12,.88) 40%,rgba(5,7,12,0));z-index:9500;pointer-events:none}
#tlt{display:flex;justify-content:space-between;gap:30px;font:600 16px Inter,sans-serif;color:rgba(203,213,225,.85);padding-top:16px;margin-bottom:7px;white-space:nowrap}
#tlt b{color:#93C5FD;font-weight:700} #tlt em{font-style:normal;color:rgba(148,163,184,.75);margin-right:8px}
#tlr em{font:700 12px Inter,sans-serif;border:1px solid rgba(148,163,184,.45);border-radius:5px;padding:1px 6px;margin-right:9px;color:rgba(203,213,225,.85)} #tlr b{color:#FDE68A}
#tlb{display:flex;gap:5px;height:7px;pointer-events:auto;cursor:pointer}
.sg{position:relative;border-radius:4px;background:rgba(148,163,184,.22);overflow:hidden} .sg:hover{background:rgba(148,163,184,.4)}
.sg i{position:absolute;left:0;top:0;bottom:0;width:0;background:#60A5FA;border-radius:4px} .sg.done i{width:100%;background:rgba(96,165,250,.5)}
#help kbd{font:600 13px 'JetBrains Mono',monospace;background:#1e293b;border-radius:5px;padding:2px 7px;margin-right:8px;color:#e2e8f0}"""

PLAYER_JS = r"""
(function(){
  // Player: the first step plays when the page opens; every step then WAITS at its end until Space / Right; it stops
  // picture END_HOLD s, fades and loops. Space (or a click) freezes / resumes. Right / Left jump a step. M or Esc: the map.
  var NAME=%(name)s, BEATS=%(beats)s, PREV=%(prev)s, NEXT=%(next)s, TITLE=%(title)s, LAB=%(labels)s;
  var STEP_HOLD=1.0, END_HOLD=5.0, LAST=BEATS.length-1;
  var tl=window.__timelines[NAME]; var i=0, seg=null, timer=null, paused=false, holdEnd=0, waiting=false;   // waiting: at the end of a step, until Space
  var stage=document.getElementById('stage'), fade=document.getElementById('fade'), hud=document.getElementById('hud'), pz=document.getElementById('pz');
  function fit(){var s=Math.min(innerWidth/1920,innerHeight/1080);stage.style.transform='translate('+((innerWidth-1920*s)/2)+'px,'+((innerHeight-1080*s)/2)+'px) scale('+s+')';}
  addEventListener('resize',fit); fit();
  var tlx=document.getElementById('tlx');
  if(location.hash==='#still'){ tlx.style.display='none'; tl.pause(BEATS[LAST]); return; }          // the map's preview frames
  if(location.hash==='#live' && window.__mkAmbient){   // the home screen's map: moving items, OFF by default, toggled from the presenter / map
    tlx.style.display='none'; tl.pause(BEATS[LAST]); gsap.set(window.__ambientHide,{opacity:0});
    var amb=window.__mkAmbient(), on=false, ch=null;
    try{ on=localStorage.getItem('mapMotion')==='on'; amb.time(+localStorage.getItem('mapMotionT')||0); }catch(e){}
    try{ ch=new BroadcastChannel('explainer-present'); }catch(e){}
    function setOn(v){ on=v; document.body.classList.toggle('amboff',!on); amb.paused(!on);
      try{ localStorage.setItem('mapMotion',on?'on':'off'); localStorage.setItem('mapMotionT',amb.time()); }catch(e){}
      if(ch) ch.postMessage({type:'ambient-state',on:on}); }
    setInterval(function(){ if(on){ try{ localStorage.setItem('mapMotionT',amb.time()); }catch(e){} } },500);
    if(ch) ch.onmessage=function(m){ var d=m.data||{}; if(d.type==='ambient') setOn(d.on===undefined?!on:!!d.on);
      else if(d.type==='ambient-query'||d.type==='hello') ch.postMessage({type:'ambient-state',on:on}); };
    setOn(on); return; }
  var bc=null; try{ bc=new BroadcastChannel('explainer-present'); }catch(e){}
  function send(){ drawHud(); if(bc) bc.postMessage({type:'state',name:NAME,title:TITLE,step:(seg?Math.min(LAST,i+1):Math.max(1,i)),steps:LAST,paused:paused,waiting:waiting,next:(waiting&&i<LAST)?LAB[i+1]:''}); }
  function drawHud(){var h='';for(var k=1;k<=LAST;k++)h+='<b class="'+(k<=i?'on':'')+'"></b>';hud.innerHTML=h; pz.style.opacity=paused?1:0;}
  function clear(){ if(timer){clearTimeout(timer);timer=null;} if(seg){seg.kill();seg=null;} }
  function runFrom(k){
    clear(); i=k;
    if(paused){ send(); return; }
    if(i>=LAST){ tl.pause(BEATS[LAST]); send(); return; }   // no loop: it stays on the finished picture
    seg=tl.tweenFromTo(tl.time(), BEATS[i+1], {ease:'none', onComplete:function(){ seg=null; i++; waiting = i<LAST; send(); }});
    send();
  }
  function loop(){ fade.style.opacity=1; timer=setTimeout(function(){ tl.pause(0); fade.style.opacity=0; runFrom(0); }, 450); }
  function jump(k){ clear(); waiting=false; i=Math.max(0,Math.min(LAST,k)); fade.style.opacity=0; tl.pause(BEATS[i]); runFrom(i); }
  // Left, like a video player: restart this step, but within its first 1.5 s go to the previous one
  function back(){ var into=tl.time()-BEATS[i]; jump(seg && into>1.5 ? i : i-1); }
  // Right: mid-step, jump to the end of this step and freeze there; frozen at the end of a step, play the
  // next one. Waiting between steps counts as the end of a step, so Right plays the next one at once.
  function fwd(){
    if(i>=LAST && !seg) return;                       // at the finished picture Right does nothing (N goes to the next animation)
    if(waiting){ waiting=false; runFrom(i); return; }
    var atMark = !seg || Math.abs(tl.time()-BEATS[i])<1e-3;
    if(seg && !atMark){ clear(); i=Math.min(LAST,i+1); tl.pause(BEATS[i]); paused=false; waiting = i<LAST; send(); return; }
    if(paused){ paused=false; runFrom(i); return; }
    runFrom(i);
  }
  function toggle(){ if(waiting){ waiting=false; paused=false; runFrom(i); return; } if(i>=LAST && !seg) return; paused=!paused; if(paused){ if(seg) seg.pause(); if(timer){clearTimeout(timer);timer=null;} send(); }
                     else { if(seg){ seg.resume(); send(); } else runFrom(i); } }
  function go(url){ if(url) location.href=url; }
  addEventListener('keydown',function(e){
    var k=e.key; if(e.repeat) return;
    if(k===' '){e.preventDefault();toggle();}
    else if(k==='ArrowRight'||k==='PageDown'){e.preventDefault();fwd();}
    else if(k==='ArrowLeft'||k==='PageUp'){e.preventDefault();back();}
    else if(k==='Home'||k==='r'||k==='R'){jump(0);}
    else if(k==='End'){jump(LAST);}
    else if(k==='n'||k==='N'){go(NEXT);}
    else if(k==='p'||k==='P'){go(PREV);}
    else if(k==='m'||k==='M'||k==='Escape'||k==='Backspace'){go('index.html');}
    else if(k==='h'||k==='H'){tlx.style.display=tlx.style.display==='none'?'block':'none';}
    else if(k==='?'){var hp=document.getElementById('help');hp.style.display=hp.style.display==='block'?'none':'block';}
  });
  // no click-to-freeze (12/1 pm): a click only gives the window focus, so the arrow keys reach the steps
  if(bc) bc.onmessage=function(m){ var d=m.data||{}; if(d.type==='open') go(d.name+'.html'); else if(d.type==='toggle') toggle(); else if(d.type==='fwd') fwd(); else if(d.type==='back') back(); else if(d.type==='map') go('index.html');
                                     else if(d.type==='next') go(NEXT); else if(d.type==='prev') go(PREV);
                                     else if(d.type==='hello') send(); };
  // the timeline: one segment per step, sized by its length; click a segment to jump there
  var tlb=document.getElementById('tlb'), tll=document.getElementById('tll'), tlr=document.getElementById('tlr'), segs=[];
  for(var k=0;k<LAST;k++){ var d=document.createElement('div'); d.className='sg'; d.style.flex=(BEATS[k+1]-BEATS[k])+' 1 0'; d.title=LAB[k+1];
    d.innerHTML='<i></i>'; (function(k){ d.addEventListener('click',function(e){ e.stopPropagation(); jump(k); }); })(k); tlb.appendChild(d); segs.push(d); }
  function fmtS(x){ x=Math.max(0,Math.ceil(x)); return x>=60 ? Math.floor(x/60)+':'+('0'+(x%%60)).slice(-2) : x+' s'; }
  function hold(){ return timer && holdEnd>performance.now() ? (holdEnd-performance.now())/1000 : 0; }
  function tick(){
    var t=tl.time(), k=0; while(k<LAST-1 && t>=BEATS[k+1]-1e-3) k++;
    var atEnd = i>=LAST && !seg;
    for(var j=0;j<LAST;j++){ var f=segs[j].firstChild; segs[j].className='sg'+(j<k||atEnd?' done':'');
      f.style.width = (j===k && !atEnd) ? Math.max(0,Math.min(1,(t-BEATS[j])/(BEATS[j+1]-BEATS[j])))*100+'%%' : ''; }
    // the step being played (or just reached): step s covers BEATS[s-1] < t <= BEATS[s]  (12/1 pm fix: it showed the last
    // step REACHED, so it said "Step 1" all through step 2)
    var s=1; while(s<LAST && t>BEATS[s]+1e-3) s++;
    tll.innerHTML = (paused?'<b>Frozen</b> · ':'') + 'Step '+s+' of '+LAST+' · '+LAB[s];
    tlr.innerHTML = waiting && i<LAST ? '<em>Space</em> Next: <b>'+LAB[i+1]+'</b>' : (i>=LAST && !seg ? '<span style="color:rgba(148,163,184,.75)">The end. N: next animation</span>' : '');
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
  tl.pause(0); setTimeout(function(){ runFrom(0); }, 350);
})();
"""

HELP = ("It plays by itself step by step and stops on the finished picture.<br>"
        "<kbd>Space</kbd>: freeze / resume<br><kbd>Right</kbd><kbd>Left</kbd> jump a step<br><kbd>R</kbd> from the start "
        "<kbd>End</kbd> the finished picture<br><kbd>M</kbd><kbd>Esc</kbd> back to the map &nbsp; <kbd>N</kbd><kbd>P</kbd> next / previous<br>"
        "<kbd>H</kbd> step dots &nbsp; <kbd>?</kbd> this help")


class Comp:
    def __init__(self, name, title, part="", when="", desc=""):
        self.name, self.title, self.part, self.when, self.desc = name, title, part, when, desc
        self.tk = page.Tk(); self.parts = []; self.css = [CSS]; self.beats = [0.0]; self.marks = ["Start"]; self.dur = None
        self.T = 0.0

    def add(self, *h): self.parts.extend(h)
    def style(self, s): self.css.append(s)
    def mark(self, t, label=""):
        """A pause point for the keypress player: the picture at t is a complete step he can talk over."""
        self.beats.append(round(float(t), 3)); self.marks.append(label)

    # timeline sugar
    def fin(self, sel, t, d=0.45, **k): fin(self.tk, sel, t, d, **k)
    def fout(self, sel, t, d=0.3): fout(self.tk, sel, t, d)
    def js(self, s): self.tk.add(s)

    def html(self):
        return '<div class="scene" id="s1"><div class="sbg"></div>' + "".join(self.parts) + "</div>"

    def write(self):
        assert self.dur, "set comp.dur"
        if not hasattr(self, 'labels_by_t'): self.labels_by_t = {round(b, 3): m for b, m in zip(self.beats, self.marks)}
        bs = sorted(set(b for b in self.beats if b <= self.dur + 1e-6))
        if bs[-1] < self.dur - 0.05: bs.append(round(self.dur, 3))
        self.beats = bs
        self.labels = [self.labels_by_t.get(round(b, 3), '') or ('Start' if b == 0 else 'The finished picture') for b in bs]
        proj = os.path.join(ROOT, "proj", self.name)
        page.write(proj, self.name, [("s1", 0, self.html(), True)], self.tk, self.dur, extra_css="".join(self.css))
        # the present page: same composition, local GSAP, scaled to the window, keypress player
        idx = open(os.path.join(proj, "index.html"), encoding="utf-8").read()
        idx = idx.replace('https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js', 'lib/gsap.min.js')
        idx = idx.replace('https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/MotionPathPlugin.min.js', 'lib/MotionPathPlugin.min.js')
        idx = idx.replace('<title>', '<title>')  # no-op
        order = _order()
        k = order.index(self.name) if self.name in order else -1
        prev = json.dumps(order[k - 1] + ".html") if k > 0 else "null"
        nxt = json.dumps(order[k + 1] + ".html") if 0 <= k < len(order) - 1 else "null"
        idx = idx.replace("</style>", PLAYER_CSS + "</style>", 1)
        idx = idx.replace('<div id="root"', '<div id="stage"><div id="root"', 1)
        idx = idx.replace("</div><script>gsap.registerPlugin", "</div></div><div id=fade></div><div id=pz>Paused</div><div id=hud></div><div id=tlx><div id=tlt><span id=tll></span><span id=tlr></span></div><div id=tlb></div></div><div id=help>" + HELP + "</div><script>gsap.registerPlugin", 1)
        idx = idx.replace("</body>", "<script>" + PLAYER_JS % dict(name=json.dumps(self.name), beats=json.dumps(self.beats), prev=prev, next=nxt, title=json.dumps(self.title), labels=json.dumps(self.labels)) + "</script></body>")
        idx = idx.replace("<head>", f"<head><title>{esc(self.title)}</title>", 1)
        os.makedirs(os.path.join(ROOT, "present"), exist_ok=True)
        open(os.path.join(ROOT, "present", self.name + ".html"), "w", encoding="utf-8").write(idx)
        meta = dict(name=self.name, title=self.title, part=self.part, when=self.when, desc=self.desc, dur=self.dur, beats=self.beats, marks=self.labels)
        json.dump(meta, open(os.path.join(proj, "anim.json"), "w"), indent=1)
        return proj

    def main(self):
        proj = self.write()
        print(f"{self.name}: {self.dur:.2f}s, {len(self.beats) - 1} steps -> {proj}")
        a = sys.argv[1:]
        if "--snap" in a:
            v = a[a.index("--snap") + 1]
            ts = self.beats[1:] if v == "beats" else [float(x) for x in v.split(",")]
            r = page.snapshot(proj, ts, os.path.join(proj, "snaps"))
            if r.returncode: print(r.stdout[-800:], r.stderr[-800:])
        if "--mid" in a:   # mid-step frames every 0.75 s, to catch things that hang around between steps
            ts = [round(x * 0.75, 2) for x in range(1, int(self.dur / 0.75) + 1)]
            r = page.snapshot(proj, ts, os.path.join(proj, "mid"))
            if r.returncode: print(r.stdout[-800:], r.stderr[-800:])
        if "--audit" in a:
            audit(proj, self.name, [max(0.0, b - 0.02) for b in self.beats[1:]])
        if "--render" in a:
            out = os.path.join(ROOT, "out", self.name + ".mp4")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            page.render(proj, out, "high"); print("rendered", out)
            os.makedirs(os.path.join(ROOT, "present", "thumbs"), exist_ok=True)
            try:
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.05", "-i", out, "-frames:v", "1", "-vf", "scale=480:-1",
                                os.path.join(ROOT, "present", "thumbs", self.name + ".jpg")], check=False)
            except FileNotFoundError:
                print("ffmpeg not found: no thumbnail from the MP4 (the --snap beats thumbnail is used)")
        if "--snap" in a and os.path.isdir(os.path.join(proj, "snaps")):   # the grid's thumbnail: the finished picture
            fr = sorted(f for f in os.listdir(os.path.join(proj, "snaps")) if f.startswith("frame-") and f.endswith(".png"))
            th = os.path.join(ROOT, "present", "thumbs", self.name + ".jpg")
            if fr and v == "beats":
                from PIL import Image
                os.makedirs(os.path.dirname(th), exist_ok=True)
                im = Image.open(os.path.join(proj, "snaps", fr[-1])).convert("RGB"); im.thumbnail((480, 270)); im.save(th, quality=88)


def _order():
    p = os.path.join(ROOT, "ORDER.txt")
    if not os.path.exists(p): return []
    return [l.split()[0] for l in open(p, encoding="utf-8") if l.strip() and not l.startswith("#")]


def audit(proj, name, times):
    js = os.path.join(HERE, "audit.mjs")
    r = subprocess.run(["node", js, os.path.join(proj, "index.html"), name, ",".join(f"{t:.3f}" for t in times)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(r.stdout[-6000:] or r.stderr[-3000:])
    return r.stdout
