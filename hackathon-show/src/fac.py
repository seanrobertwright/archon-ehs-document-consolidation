"""Style kit: palette, fonts, CSS classes and the GSAP timeline helpers every animation uses.

Dark navy canvas, glowing round nodes with Lucide icons, a small glowing "work dot" that rides paths, Inter for labels,
JetBrains Mono for code. All positions are in a 1920x1080 canvas; all times are seconds on the animation's timeline.
icon(name) reads lucide/package/icons/<name>.svg (browse https://lucide.dev/icons for names).
Change the palette here to re-brand every animation at once."""
import html, math, os

HERE = os.path.dirname(os.path.abspath(__file__))
LUC = os.path.join(HERE, "lucide", "package", "icons")
W, H, M = 1920, 1080, 60
BLUE, LBLUE, ORANGE, LORANGE = "#3B82F6", "#60A5FA", "#D97757", "#F0A07F"
RED, GREEN, AMBER, INK, INK2, INK3 = "#F87171", "#4ADE80", "#FBBF24", "#F5F7FB", "#93A1B8", "#5B6B86"
PURPLE = "#A78BFA"
SURF, SURF2, LINE = "#0E1525", "#131C30", "rgba(148,163,184,.28)"

FONTS = "".join(f"@font-face{{font-family:'{fam}';src:url(fonts/{fn}-{w}.woff2) format('woff2');font-weight:{w};font-style:normal}}"
                for fam, fn, ws in (("Inter", "inter", (400, 500, 600, 700, 800)), ("JetBrains Mono", "jetbrains-mono", (400, 500, 700)),
                                    ("CC Mono", "cascadia-mono", (400, 600, 700))) for w in ws)

CSS = FONTS + f"""
.ic svg{{width:100%;height:100%;display:block}}
.sbg{{position:absolute;inset:0;background:linear-gradient(to bottom,#07090f 0%,rgba(30,58,138,.42) 55%,#080a13 100%),#07090F}}
.a{{position:absolute}}
.lbl{{font-family:Inter;font-weight:700;color:{INK};letter-spacing:-0.01em;white-space:nowrap}}
.sub{{font-family:Inter;font-weight:500;color:{INK2};white-space:nowrap}}
.mono{{font-family:'JetBrains Mono',monospace;font-weight:500}}
.node{{position:absolute;border-radius:50%;display:flex;align-items:center;justify-content:center;background:{SURF2};
  border:3px solid currentColor;box-shadow:0 0 0 8px rgba(7,9,15,.9),0 0 34px -4px currentColor}}
.glow{{position:absolute;border-radius:50%;opacity:0;pointer-events:none}}
.wdot{{position:absolute;left:-9px;top:-9px;width:18px;height:18px;border-radius:50%;opacity:0}}
.tcard{{position:absolute;width:74px;height:52px;border-radius:10px;background:#1B2A4A;border:2px solid {LBLUE};
  box-shadow:0 0 22px rgba(96,165,250,.55);display:flex;flex-direction:column;justify-content:center;gap:7px;padding:0 11px}}
.tcard i{{display:block;height:6px;border-radius:3px;background:rgba(219,234,254,.85)}} .tcard i+i{{width:60%;background:rgba(147,161,184,.8)}}
.tcard.or{{background:#3A2216;border-color:{LORANGE};box-shadow:0 0 22px rgba(217,119,87,.55)}}
.panel{{position:absolute;border-radius:22px;background:{SURF};border:2px solid {LINE};box-shadow:0 24px 70px rgba(0,0,0,.5)}}
.win{{position:absolute;border-radius:16px;overflow:hidden;background:#0B111D;border:2px solid rgba(148,163,184,.30);box-shadow:0 30px 80px rgba(0,0,0,.55)}}
.wbar{{height:44px;display:flex;align-items:center;gap:10px;padding:0 18px;background:#141C2C;border-bottom:1px solid rgba(148,163,184,.16)}}
.wbar b{{width:13px;height:13px;border-radius:50%;display:block}}
.url{{margin-left:16px;flex:1;height:28px;border-radius:8px;background:#0B111D;color:{INK2};font:500 18px 'JetBrains Mono';display:flex;align-items:center;padding:0 12px}}
.paper{{position:absolute;overflow:hidden;border-radius:16px;box-shadow:0 30px 80px rgba(0,0,0,.65),0 0 0 1px rgba(255,255,255,.08)}}
.paper img{{display:block;width:100%;height:100%}}
.chip{{position:absolute;display:flex;align-items:center;gap:14px;padding:12px 22px;border-radius:16px;background:{SURF2};border:2px solid {LINE};
  font:700 30px Inter;color:{INK};white-space:nowrap}}
"""


# ------------------------------------------------------------------ small helpers
def esc(s): return html.escape(s, quote=False)


def icon(name, size, color, sw=2.0):
    s = open(os.path.join(LUC, name + ".svg"), encoding="utf-8").read()
    s = s[s.index("<svg"):]
    s = s.replace('stroke-width="2"', f'stroke-width="{sw}"').replace('width="24"', "").replace('height="24"', "")
    s = s.replace('class="lucide', 'class="x-lucide')
    return f'<div class="ic" style="width:{size}px;height:{size}px;color:{color};flex:none">{s}</div>'


def fin(tk, sel, t, d=0.45, **frm):
    f = ",".join(f"{k}:{v}" for k, v in {"opacity": 0, **frm}.items())
    to_ = ",".join(f"{k}:{v}" for k, v in {"opacity": 1, **{k: (1 if k == "scale" else 0) for k in frm}}.items())
    tk.add(f"tl.fromTo('{sel}',{{{f}}},{{{to_},duration:{d},ease:'power3.out',immediateRender:false}},{t:.3f});")


def fout(tk, sel, t, d=0.3):
    tk.add(f"tl.to('{sel}',{{opacity:0,duration:{d},ease:'power1.out'}},{t:.3f});")


def to(tk, sel, t, d, props, ease="power2.inOut"):
    tk.add(f"tl.to('{sel}',{{{props},duration:{d},ease:'{ease}'}},{t:.3f});")


def ft(tk, sel, t, d, frm, to_, ease="power2.inOut"):
    tk.add(f"tl.fromTo('{sel}',{{{frm}}},{{{to_},duration:{d},ease:'{ease}',immediateRender:false}},{t:.3f});")


def setp(tk, sel, t, props):
    tk.add(f"tl.set('{sel}',{{{props}}},{t:.3f});")


def draw(tk, sel, t, d=0.6, ease="power2.inOut"):
    """Draw an SVG path that has pathLength=1, stroke-dasharray 1 and stroke-dashoffset 1."""
    tk.add(f"tl.set('{sel}',{{opacity:1}},{t:.3f});tl.fromTo('{sel}',{{attr:{{'stroke-dashoffset':1}}}},{{attr:{{'stroke-dashoffset':0}},duration:{d},ease:'{ease}',immediateRender:false}},{t:.3f});")


def ride(tk, sel, path, t, d, ease="power1.inOut", start=0, end=1):
    """Move an absolutely positioned element (centred on its own box) along an SVG path (MotionPathPlugin)."""
    tk.add(f"tl.fromTo('{sel}',{{motionPath:{{path:'{path}',start:{start},end:{start}}}}},"
           f"{{motionPath:{{path:'{path}',start:{start},end:{end}}},duration:{d},ease:'{ease}',immediateRender:false}},{t:.3f});")


def wrap(sid, out, bg=True):
    return f'<div class="scene" id="{sid}">{"<div class=sbg></div>" if bg else ""}{"".join(out)}</div>'


def path_el(pid, d, color, w=4, dash=None, op=0, extra=""):
    da = f'stroke-dasharray="{dash}"' if dash else 'pathLength="1" stroke-dasharray="1" stroke-dashoffset="1"'
    return f'<path id="{pid}" d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round" {da} style="opacity:{op}" {extra}/>'


def arrowhead(aid, x, y, ang, color, s=16, op=0):
    """A filled arrowhead with its tip at (x, y) pointing along ang (degrees)."""
    a = math.radians(ang); p = []
    for dx, dy in ((0, 0), (-s, -s * 0.6), (-s, s * 0.6)):
        p.append((x + dx * math.cos(a) - dy * math.sin(a), y + dx * math.sin(a) + dy * math.cos(a)))
    return f'<polygon id="{aid}" points="{" ".join(f"{px:.1f},{py:.1f}" for px, py in p)}" fill="{color}" style="opacity:{op}"/>'


def tcard(cid, x, y, theme="blue", op=0, z=30):
    cls = "tcard or" if theme == "orange" else "tcard"
    return f'<div class="{cls}" id="{cid}" style="left:-37px;top:-26px;opacity:{op};z-index:{z}"><i></i><i></i></div>'


def _rgba(hexc, a):
    h = hexc.lstrip("#"); return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{a})"


def wdot(did, color=LBLUE, z=34, size=18):
    """The work dot: a bright core with a faint halo ring and a soft glow (Archon console flow dot)."""
    return (f'<div class="wdot" id="{did}" style="width:{size}px;height:{size}px;left:{-size / 2}px;top:{-size / 2}px;background:{color};z-index:{z};'
            f'box-shadow:0 0 0 {round(size * 0.42)}px {_rgba(color, .22)},0 0 {round(size * 1.2)}px {round(size * 0.25)}px {_rgba(color, .6)}"></div>')


def place(tk, sel, x, y, t=0.0):
    """Put a centred-at-origin element (dot) at (x, y) in its layer's coordinates."""
    tk.add(f"tl.set('{sel}',{{x:{x:.1f},y:{y:.1f}}},{t:.3f});")


# ------------------------------------------------------------------ the master map geometry (canvas px)
