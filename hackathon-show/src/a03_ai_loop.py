"""03 The AI loop: bounded AI judgment. The model only judges; scripts open and store.
Facts (ehs-document-consolidation.yaml ai-classify / ai-gap-review loop_groups, docs/operator-guide.md "Hosted AI"):
- Each loop is three nodes: a script opens a batch from the private queue (ai_next), a model node with no tools
  (allowed_tools: []) judges it and returns schema-checked JSON (ai-judge), a script validates and stores it (ai_submit).
- until_bash ends the loop when remaining is 0 (max_iterations 25).
- Restricted and sensitive items never enter a batch. Answers are stored as unapproved suggestions.
- Items over the usage cap stay pending and are listed in the receipt."""
from kit import *  # noqa: F401,F403
from kit import Comp, tw, centres, node, glow_el, line_el, _rgba
from fac import tcard

c = Comp("03-ai-loop", "The AI only judges", "The workflow", "",
         "A script opens a batch, a model with no tools judges it, a script stores an unapproved suggestion")
tk = c.tk; parts = []; A = parts.append

# ---------------------------------------------------------------- geometry
CY = 500
QX, QW = 90, 330                       # private queue panel
QCH = 46; QGAP = 12; QHEAD = 66
QITEMS = [("q0", "file-text", LBLUE, "Item"), ("q1", "file-text", LBLUE, "Item"), ("q2", "lock", AMBER, "Restricted"),
          ("q3", "file-text", LBLUE, "Item"), ("q4", "lock", AMBER, "Restricted")]
QH = QHEAD + len(QITEMS) * QCH + (len(QITEMS) - 1) * QGAP + 22
QY = CY - QH / 2
OX = 640; OR = 52                      # script opens a batch
JX = 990; JR = 66; JB = 330            # the model, inside its no-tools box (JB square)
VX = 1340; VR = 52                     # script validates and stores
SX, SW = 1510, 360                     # stored suggestions panel
SCH = 50; SGAP = 14; SHEAD = 66
SITEMS = [("sg0", "lightbulb", PURPLE, "Suggestion"), ("sg1", "lightbulb", PURPLE, "Suggestion"), ("sg2", "hourglass", SLATE, "Over the cap: pending")]
SH = SHEAD + len(SITEMS) * SCH + (len(SITEMS) - 1) * SGAP + 22
SY = CY - SH / 2
ARC_Y = CY + 245                       # the repeat arc, under everything

# what is on screen at each stop, centred
SPAN1 = (QX, OX + 110); SPAN2 = (QX, JX + JB / 2); SPAN3 = (QX, SX + SW)
OFF = [W / 2 - sum(s) / 2 for s in (SPAN1, SPAN2, SPAN3)]

# ---------------------------------------------------------------- html
svg = []
def seg(pid, x0, x1, col):
    svg.append(line_el(pid, f"M{x0},{CY} L{x1},{CY}", col, 3)); svg.append(arrowhead(pid + "h", x1 + 2, CY, 0, col, 13))
seg("lq", QX + QW + 14, OX - OR - 14, _rgba(SLATE, .8))
seg("lo", OX + OR + 12, JX - JB / 2 - 12, _rgba(SLATE, .8))
seg("lj", JX + JB / 2 + 12, VX - VR - 14, _rgba(SLATE, .8))
seg("lv", VX + VR + 12, SX - 14, _rgba(SLATE, .8))
arc = f"M{VX},{CY + VR + 52} C{VX},{ARC_Y} {VX - 80},{ARC_Y} {JX},{ARC_Y} C{OX + 80},{ARC_Y} {OX},{ARC_Y} {OX},{CY + OR + 60}"
svg.append(line_el("rep", arc, _rgba(PURPLE, .9), 3, dash="8 8"))
svg.append(arrowhead("reph", OX, CY + OR + 56, -90, PURPLE, 13))
A(f'<svg class="a" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="left:0;top:0;overflow:visible;z-index:3">{"".join(svg)}</svg>')

def panel(pid, x, y, w, h, title, col, items, ch, gap, head):
    A(f'<div class="box" id="{pid}" data-box style="left:{x}px;top:{y:.0f}px;width:{w}px;height:{h:.0f}px;opacity:0;border-color:{_rgba(col, .4)}"></div>')
    A(f'<div class="a lbl" id="{pid}T" style="left:{x + 16}px;top:{y + 20:.0f}px;width:{w - 32}px;text-align:center;font-size:25px;opacity:0;z-index:5">{esc(title)}</div>')
    for i, (iid, ic, icol, lab) in enumerate(items):
        top = y + head + i * (ch + gap)
        A(f'<div class="a" id="{iid}" style="left:{x + 22}px;top:{top:.0f}px;width:{w - 44}px;height:{ch}px;box-sizing:border-box;border-radius:12px;'
          f'background:#13203A;border:2px solid {_rgba(icol, .55)};display:flex;align-items:center;gap:12px;padding:0 16px;opacity:0;z-index:5">'
          f'{icon(ic, 24, icol, 2)}<span class="lbl" style="font-size:21px;font-weight:600">{esc(lab)}</span></div>')
panel("pq", QX, QY, QW, QH, "Private queue", LBLUE, QITEMS, QCH, QGAP, QHEAD)
panel("ps", SX, SY, SW, SH, "Stored, unapproved", PURPLE, SITEMS, SCH, SGAP, SHEAD)
nl = "Restricted: never sent"
A(f'<div class="cap" id="qcap" style="left:{QX}px;top:{QY + QH + 16:.0f}px;width:{QW}px;text-align:center;color:{AMBER};font-size:23px;opacity:0">{nl}</div>')

A(glow_el("go", OX, CY, 100, TEAL)); A(node("no", OX, CY, OR, "inbox", TEAL, "Script opens a batch", size=22, lab_w=230))
A(f'<div class="a" id="jb" data-box style="left:{JX - JB / 2}px;top:{CY - JB / 2}px;width:{JB}px;height:{JB}px;border-radius:26px;'
  f'border:2px dashed {_rgba(PURPLE, .55)};background:{_rgba(PURPLE, .05)};opacity:0"></div>')
jt = "No tools"
A(f'<div class="a" id="jbT" style="left:{JX - JB / 2}px;top:{CY - JB / 2 + 18}px;width:{JB}px;display:flex;justify-content:center;align-items:center;gap:10px;opacity:0;z-index:5">'
  f'{icon("ban", 24, CORAL, 2)}<span class="mono" style="font-size:21px;color:{CORAL}">{jt}</span></div>')
A(glow_el("gj", JX, CY, 120, PURPLE)); A(node("nj", JX, CY + 8, JR, "bot", PURPLE, "Model judges", size=22, lab_w=230, lab_dy=JR + 12))
A(glow_el("gv", VX, CY, 100, TEAL)); A(node("nv", VX, CY, VR, "shield-check", TEAL, "Script checks, stores", size=22, lab_w=250))
rl = "Repeats until none remain"
A(f'<div class="a lbl" id="repL" style="left:{JX - 200}px;top:{ARC_Y + 14}px;width:400px;text-align:center;font-size:23px;color:#C4B5FD;opacity:0">{rl}</div>')
for b in ("b1", "b2"):
    A(f'<div class="a" id="{b}w" style="left:0;top:0;z-index:9">{tcard(b, 0, 0, z=9)}</div>')

c.add(f'<div class="a" id="grp" style="left:0;top:0;width:{W}px;height:{H}px">{"".join(parts)}</div>')

# ---------------------------------------------------------------- timeline
def glow(gid, t):
    tk.add(f"tl.fromTo('#{gid}',{{opacity:0}},{{opacity:1,duration:0.3,yoyo:true,repeat:1,repeatDelay:0.2,immediateRender:false}},{t:.3f});")
def rider(sel, d, t, dur):
    tk.add(f"tl.set('{sel}',{{opacity:1}},{t:.3f});"); ride(tk, sel, d, t, dur, "power1.inOut")

setp(tk, "#grp", 0, f"x:{OFF[0]:.0f}")
fin(tk, "#pq", 0.1, 0.45, x=-16); fin(tk, "#pqT", 0.2, 0.4, y=8)
for i, (iid, *_r) in enumerate(QITEMS): fin(tk, f"#{iid}", 0.3 + 0.08 * i, 0.35, x=-10)
draw(tk, "#lq", 0.8, 0.4); fin(tk, "#lqh", 1.15, 0.15)
fin(tk, "#no", 0.9, 0.45, scale=0.6); fin(tk, "#noL", 1.0, 0.4, y=8)
# the two plain items leave as a batch; the restricted ones stay and glow amber
qy = lambda i: QY + QHEAD + i * (QCH + QGAP) + QCH / 2
t = 1.5
rider("#b1", f"M{QX + QW / 2},{qy(0)} C{QX + QW + 60},{qy(0)} {OX - 120},{CY} {OX},{CY}", t, 1.0)
rider("#b2", f"M{QX + QW / 2},{qy(3)} C{QX + QW + 60},{qy(3)} {OX - 120},{CY} {OX},{CY}", t + 0.15, 1.0)
for iid in ("q0", "q1", "q3"): to(tk, f"#{iid}", t, 0.3, "opacity:0.35")
for iid in ("q2", "q4"):
    tk.add(f"tl.fromTo('#{iid}',{{boxShadow:'0 0 0 0 rgba(251,191,36,0)'}},{{boxShadow:'0 0 26px 2px rgba(251,191,36,.6)',duration:0.35,yoyo:true,repeat:1,immediateRender:false}},{t + 0.4:.3f});")
fin(tk, "#qcap", t + 0.6, 0.4, y=8)
glow("go", t + 1.0)
fout(tk, "#b2", t + 1.15, 0.15)
c.mark(t + 1.9, "A script opens a batch; restricted stays")

# step 2: slide, the model judges inside its no-tools box
t = t + 2.2
to(tk, "#grp", t, 0.6, f"x:{OFF[1]:.0f}")
fin(tk, "#jb", t + 0.5, 0.45, scale=0.95); fin(tk, "#jbT", t + 0.7, 0.4, y=8)
fin(tk, "#nj", t + 0.6, 0.45, scale=0.6); fin(tk, "#njL", t + 0.7, 0.4, y=8)
draw(tk, "#lo", t + 0.8, 0.35); fin(tk, "#loh", t + 1.1, 0.15)
rider("#b1", f"M{OX},{CY} L{JX},{CY + 8}", t + 1.2, 0.9)
glow("gj", t + 2.0)
c.mark(t + 3.0, "The model judges, with no tools")

# step 3: slide, the answer is checked and stored unapproved; the loop repeats
t = t + 3.3
to(tk, "#grp", t, 0.6, f"x:{OFF[2]:.0f}")
fin(tk, "#nv", t + 0.5, 0.45, scale=0.6); fin(tk, "#nvL", t + 0.6, 0.4, y=8)
draw(tk, "#lj", t + 0.6, 0.35); fin(tk, "#ljh", t + 0.9, 0.15)
fin(tk, "#ps", t + 0.7, 0.45, x=16); fin(tk, "#psT", t + 0.8, 0.4, y=8)
draw(tk, "#lv", t + 0.9, 0.35); fin(tk, "#lvh", t + 1.2, 0.15)
rider("#b1", f"M{JX},{CY + 8} L{VX},{CY}", t + 1.1, 0.8); glow("gv", t + 1.8)
sy = lambda i: SY + SHEAD + i * (SCH + SGAP) + SCH / 2
rider("#b1", f"M{VX},{CY} C{VX + 120},{CY} {SX - 80},{sy(0)} {SX + SW / 2},{sy(0)}", t + 2.0, 0.8)
fout(tk, "#b1", t + 2.75, 0.2)
fin(tk, "#sg0", t + 2.7, 0.35, scale=0.8); fin(tk, "#sg1", t + 2.85, 0.35, scale=0.8)
draw(tk, "#rep", t + 3.0, 1.0); fin(tk, "#reph", t + 3.9, 0.15); fin(tk, "#repL", t + 3.4, 0.4, y=8)
fin(tk, "#sg2", t + 3.6, 0.4, x=10)
c.dur = round(t + 4.8, 2)
c.mark(c.dur, "Checked, stored unapproved; repeats")

if __name__ == "__main__":
    c.main()
