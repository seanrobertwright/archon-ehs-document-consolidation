"""02 One copy: many scattered copies of the same file become one verified copy, filed by program, with every
source path kept and links to its records and a finding.
Facts (archon-ehs-document-consolidation, docs/validation-results.md and EHS-Workflow-Spec.md):
- 12 identical occurrences, including a personal copy, are staged as one placement (one per access boundary).
- Originals are never modified; every source occurrence stays traceable from the staged copy.
- Staged copies are hash-verified (SHA-256 in manifest.json).
- Layout: Programs/<subject>/ and Records/<subject>/<year>/ are sibling trees; a missing referenced form becomes a
  "not located" finding with a landing folder."""
from kit import *  # noqa: F401,F403
from kit import Comp, tw, centres, node, glow_el, line_el, _rgba

c = Comp("02-one-copy", "Many copies become one", "The workflow", "",
         "The same procedure in four places is staged once, by program, with every source kept")
tk = c.tk; A = c.add

# ---------------------------------------------------------------- geometry
ROOTS = [("lg", "Legacy drive", "hard-drive"), ("md", "My Documents", "user-round"),
         ("co", "Corporate", "building-2"), ("em", "Email archive", "mail")]
PX, PW, PH, PG = 90, 680, 104, 24              # source panels: left, width, height, gap
CY = 560                                       # vertical centre of the whole picture
PY = centres(len(ROOTS), CY, PH + PG)           # panel centre ys
HASH = "a3f9"
CHW = round(22 + 10 + tw(HASH, 21, 600, mono=True) + 2 * 14 + 4)   # chip: icon, gap, hash, padding, border
CHH = 50
CH_GAP = 16
CH_X0 = PX + PW - 24 - (3 * CHW + 2 * CH_GAP)  # chips right-aligned, 24 px from the panel edge
CARD_W, CARD_H = 320, 250
CARD_X = 900; CARD_L = CARD_X; CARD_R = CARD_X + CARD_W
DX, DW, DH = 1330, 480, 128                    # destinations: left, width, height
DY = centres(3, CY, 172)
DEST = [("dp", "folder-open", GREEN, "Program folder", "Programs/Hot Work/Site/"),
        ("dr", "archive", LBLUE, "Linked records", "Records/Hot Work/2025/"),
        ("df", "search-x", AMBER, "Linked finding", "Fire watch form: not located")]

# offsets so what is on screen is centred at each stop
SPAN1 = (PX, PX + PW); SPAN2 = (PX, CARD_R); SPAN3 = (PX, DX + DW)
OFF1 = W / 2 - sum(SPAN1) / 2; OFF2 = W / 2 - sum(SPAN2) / 2; OFF3 = W / 2 - sum(SPAN3) / 2

# ---------------------------------------------------------------- html
grp = []
# lines (one svg layer inside the group)
svg = []
for i, (k, _l, _ic) in enumerate(ROOTS):
    y0 = PY[i]; y1 = CY + (i - 1.5) * 34
    x0 = PX + PW + 14; x1 = CARD_L - 16
    svg.append(line_el(f"l{k}", f"M{x0},{y0} C{x0 + 70},{y0} {x1 - 70},{y1} {x1},{y1}", _rgba(TEAL, .85), 3))
    svg.append(arrowhead(f"l{k}h", x1 + 2, y1, 0, TEAL, 13))
for i, (k, *_r) in enumerate(DEST):
    y1 = DY[i]; x0 = CARD_R + 14; x1 = DX - 16
    svg.append(line_el(f"o{k}", f"M{x0},{CY} C{x0 + 60},{CY} {x1 - 60},{y1} {x1},{y1}", _rgba(DEST[i][2], .85), 3))
    svg.append(arrowhead(f"o{k}h", x1 + 2, y1, 0, DEST[i][2], 13))
grp.append(f'<svg class="a" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="left:0;top:0;overflow:visible;z-index:3">{"".join(svg)}</svg>')

# heading over the sources
hd = "The same procedure, 12 times"
grp.append(f'<div class="a lbl" id="hd" style="left:{PX}px;top:{PY[0] - PH / 2 - 62}px;width:{PW}px;text-align:center;font-size:30px;opacity:0">{hd}</div>')

# source panels, each with three identical chips
for i, (k, lab, ic) in enumerate(ROOTS):
    top = PY[i] - PH / 2
    grp.append(f'<div class="box" id="p{k}" data-box style="left:{PX}px;top:{top:.0f}px;width:{PW}px;height:{PH}px;opacity:0"></div>')
    grp.append(f'<div class="a" id="p{k}T" style="left:{PX + 24}px;top:{PY[i] - 17:.0f}px;display:flex;align-items:center;gap:12px;opacity:0;z-index:5">'
               f'{icon(ic, 32, INK2, 2)}<span class="lbl" style="font-size:25px">{esc(lab)}</span></div>')
    for j in range(3):
        x = CH_X0 + j * (CHW + CH_GAP)
        grp.append(f'<div class="a" id="c{k}{j}" style="left:{x}px;top:{PY[i] - CHH / 2:.0f}px;width:{CHW}px;height:{CHH}px;box-sizing:border-box;'
                   f'border-radius:12px;background:#13203A;border:2px solid {_rgba(LBLUE, .45)};display:flex;align-items:center;justify-content:center;gap:10px;opacity:0;z-index:5">'
                   f'{icon("file-text", 22, LBLUE, 2)}<span class="mono" style="font-size:21px;font-weight:600;color:{INK}">{HASH}</span></div>')
cap1 = "Originals stay where they are"
grp.append(f'<div class="cap" id="cap1" style="left:{PX}px;top:{PY[-1] + PH / 2 + 22:.0f}px;width:{PW}px;text-align:center;opacity:0">{cap1}</div>')

# the one verified copy
ct = CY - CARD_H / 2
grp.append(f'<div class="card2" id="card" data-box data-centre="x" style="left:{CARD_X}px;top:{ct:.0f}px;width:{CARD_W}px;height:{CARD_H}px;opacity:0;z-index:6;'
           f'display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px">'
           f'<div style="position:relative;width:76px;height:76px">{icon("file-text", 76, TEAL, 1.8)}'
           f'<div style="position:absolute;right:-14px;bottom:-8px;width:36px;height:36px;border-radius:50%;background:#0A1224">{icon("badge-check", 36, GREEN, 2)}</div></div>'
           f'<div class="lbl" style="font-size:27px">Hot Work Procedure</div>'
           f'<div class="sub" style="font-size:22px">One verified copy</div>'
           f'<div class="mono" style="font-size:19px;color:{TEAL};border:2px solid {_rgba(TEAL, .5)};border-radius:10px;padding:4px 12px">12 source paths kept</div></div>')
grp.append(glow_el("gcard", CARD_X + CARD_W / 2, CY, 210, TEAL, z=5).replace('class="glow"', 'class="glow" data-noaudit'))

# destinations
for i, (k, ic, col, title, path) in enumerate(DEST):
    top = DY[i] - DH / 2
    grp.append(f'<div class="box" id="{k}" data-box style="left:{DX}px;top:{top:.0f}px;width:{DW}px;height:{DH}px;opacity:0;'
               f'border-color:{_rgba(col, .45)};display:flex;align-items:center;gap:22px;padding:0 26px;box-sizing:border-box;z-index:5">'
               f'{icon(ic, 44, col, 2)}<div style="display:flex;flex-direction:column;gap:8px">'
               f'<span class="lbl" style="font-size:26px">{esc(title)}</span>'
               f'<span class="mono" style="font-size:20px;color:{_rgba(col, .95)};white-space:nowrap">{esc(path)}</span></div></div>')

A(f'<div class="a" id="grp" style="left:0;top:0;width:{W}px;height:{H}px">{"".join(grp)}</div>')
A(f'<div class="a" id="grpdot" style="left:0;top:0;width:{W}px;height:{H}px;z-index:40">{wdot("dot", TEAL, z=40, size=20)}</div>')

# ---------------------------------------------------------------- timeline
setp(tk, "#grp", 0, f"x:{OFF1:.0f}")
fin(tk, "#hd", 0.15, 0.45, y=10)
for i, (k, *_r) in enumerate(ROOTS):
    t = 0.3 + 0.12 * i
    fin(tk, f"#p{k}", t, 0.45, x=-20); fin(tk, f"#p{k}T", t + 0.1, 0.4, x=-12)
    for j in range(3):
        fin(tk, f"#c{k}{j}", t + 0.25 + 0.08 * j, 0.35, scale=0.7)
c.mark(2.0, "Same file, four places")

# step 2: slide left, the copies converge on one verified copy
t = 2.3
to(tk, "#grp", t, 0.6, f"x:{OFF2:.0f}")
for i, (k, *_r) in enumerate(ROOTS):
    for j in range(3):
        tk.add(f"tl.fromTo('#c{k}{j}',{{borderColor:'{_rgba(LBLUE, .45)}'}},{{borderColor:'{TEAL}',duration:0.3,immediateRender:false}},{t + 0.7 + 0.05 * (3 * i + j):.3f});")
for i, (k, *_r) in enumerate(ROOTS):
    draw(tk, f"#l{k}", t + 1.0 + 0.1 * i, 0.5); fin(tk, f"#l{k}h", t + 1.45 + 0.1 * i, 0.15)
fin(tk, "#card", t + 1.5, 0.5, scale=0.85)
tk.add(f"tl.fromTo('#gcard',{{opacity:0}},{{opacity:1,duration:0.3,yoyo:true,repeat:1,repeatDelay:0.25,immediateRender:false}},{t + 1.7:.3f});")
fin(tk, "#cap1", t + 2.0, 0.45, y=8)
c.mark(t + 3.0, "One verified copy, every path kept")

# step 3: slide again, the copy is filed and linked
t = t + 3.3
to(tk, "#grp", t, 0.6, f"x:{OFF3:.0f}")
for i, (k, *_r) in enumerate(DEST):
    draw(tk, f"#o{k}", t + 0.8 + 0.2 * i, 0.5); fin(tk, f"#o{k}h", t + 1.25 + 0.2 * i, 0.15)
    fin(tk, f"#{k}", t + 1.1 + 0.2 * i, 0.45, x=-16)
# a dot rides from the copy into the program folder (screen coordinates after the slide)
x0 = CARD_R + OFF3; x1 = DX + OFF3
d = f"M{x0},{CY} C{x0 + 60},{CY} {x1 - 60},{DY[0]} {x1 + 30},{DY[0]}"
tk.add(f"tl.set('#dot',{{opacity:1}},{t + 2.0:.3f});")
ride(tk, "#dot", d, t + 2.0, 0.9, "power1.inOut")
tk.add(f"tl.to('#dot',{{opacity:0,duration:0.25}},{t + 2.9:.3f});")
tk.add(f"tl.fromTo('#dp',{{boxShadow:'0 0 0 0 rgba(74,222,128,0)'}},{{boxShadow:'0 0 40px 4px rgba(74,222,128,.55)',duration:0.35,yoyo:true,repeat:1,immediateRender:false}},{t + 2.8:.3f});")
c.dur = round(t + 4.0, 2)
c.mark(c.dur, "Filed by program, linked to records and a finding")

if __name__ == "__main__":
    c.main()
