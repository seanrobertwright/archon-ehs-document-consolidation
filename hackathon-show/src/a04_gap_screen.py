"""04 Gap screening: documentation coverage, not compliance.
Facts (.shared/ehs/gaps.py, EHS-Workflow-Spec.md "Reading the gap register", docs/validation-results.md):
- Seven statuses: located, partial topic coverage, corporate only, possible match, not located, search incomplete,
  applicability unresolved (gaps.STATUSES).
- An expected component has a basis, e.g. an internal reference ("a referenced form that is missing (LOTO-12):
  not_located, with a landing notice").
- not_located and corporate_only get a landing folder with a generated notice
  (<destination>/_GENERATED-NOTICE-<finding>.md; forms go to Programs/<subject>/Templates).
- An unknown site fact becomes applicability_unresolved with a question in the review queue.
- No compliance verdicts."""
from kit import *  # noqa: F401,F403
from kit import Comp, tw, centres, node, glow_el, line_el, _rgba

c = Comp("04-gap-screen", "Gaps: coverage, not compliance", "The workflow", "",
         "An expected document is searched for and gets one of seven statuses; missing ones get a landing folder")
tk = c.tk; parts = []; A = parts.append

# ---------------------------------------------------------------- geometry
CY = 520
EX, EW, EH = 100, 360, 230              # the expected document card
SXN = 590; SR = 50                      # the search node
CX0, CW, CH, CG = 760, 390, 50, 14      # status chips column
ST = [("located", "Located", GREEN), ("partial", "Partial topic coverage", TEAL), ("possible", "Possible match", LBLUE),
      ("corp", "Corporate only", PURPLE), ("notloc", "Not located", AMBER), ("incomplete", "Search incomplete", SLATE),
      ("unres", "Applicability unresolved", GOLD)]
CYS = centres(len(ST), CY, CH + CG)
Y = {k: y for (k, *_r), y in zip(ST, CYS)}
RX, RW = 1310, 510                      # right-hand cards
LH = 170; LY = (Y["corp"] + Y["notloc"]) / 2 - 40       # landing folder card centre
QH = 110; QY = Y["unres"] + 30                           # question queue card centre
SPAN1 = (EX, CX0 + CW); SPAN2 = (EX, RX + RW)
OFF1 = W / 2 - sum(SPAN1) / 2; OFF2 = W / 2 - sum(SPAN2) / 2

# ---------------------------------------------------------------- html
svg = []
svg.append(line_el("le", f"M{EX + EW + 14},{CY} L{SXN - SR - 14},{CY}", _rgba(SLATE, .8), 3))
svg.append(arrowhead("leh", SXN - SR - 12, CY, 0, _rgba(SLATE, .9), 13))
for k, _l, col in ST:
    x0, x1, y1 = SXN + SR + 10, CX0 - 14, Y[k]
    svg.append(line_el(f"f{k}", f"M{x0},{CY} C{x0 + 50},{CY} {x1 - 50},{y1} {x1},{y1}", _rgba(col, .6), 2))
for k, tgt, ty in (("corp", "land", LY - 18), ("notloc", "land", LY + 18), ("unres", "q", QY)):
    col = dict((a, cc) for a, _b, cc in ST)[k]
    x0, x1, y0 = CX0 + CW + 12, RX - 16, Y[k]
    svg.append(line_el(f"o{k}", f"M{x0},{y0} C{x0 + 60},{y0} {x1 - 60},{ty} {x1},{ty}", col, 3))
    svg.append(arrowhead(f"o{k}h", x1 + 2, ty, 0, col, 13))
A(f'<svg class="a" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="left:0;top:0;overflow:visible;z-index:3">{"".join(svg)}</svg>')

# the expected document
A(f'<div class="card2" id="ex" data-box data-centre="x" style="left:{EX}px;top:{CY - EH / 2}px;width:{EW}px;height:{EH}px;opacity:0;'
  f'display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;z-index:5">'
  f'{icon("file-question", 60, LBLUE, 1.8)}<div class="lbl" style="font-size:27px">Fire watch form</div>'
  f'<div class="sub" style="font-size:21px;white-space:normal;text-align:center;line-height:1.3;width:{EW - 60}px">Expected: the Hot Work Procedure refers to it</div></div>')
A(glow_el("gs", SXN, CY, 100, LBLUE)); A(node("ns", SXN, CY, SR, "scan-search", LBLUE, "Search", size=22, lab_w=140))
for k, lab, col in ST:
    A(f'<div class="a" id="c{k}" style="left:{CX0}px;top:{Y[k] - CH / 2}px;width:{CW}px;height:{CH}px;box-sizing:border-box;border-radius:12px;'
      f'background:#13203A;border:2px solid {_rgba(col, .6)};display:flex;align-items:center;gap:12px;padding:0 18px;opacity:0;z-index:5">'
      f'<div style="width:14px;height:14px;border-radius:50%;background:{col};flex:none"></div>'
      f'<span class="lbl" style="font-size:22px;font-weight:600">{esc(lab)}</span></div>')
nb = "Never pass or fail"
A(f'<div class="cap" id="nb" style="left:{CX0}px;top:{CYS[-1] + CH / 2 + 18}px;width:{CW}px;text-align:center;opacity:0">{nb}</div>')

# landing folder card and question queue card
A(f'<div class="box" id="land" data-box style="left:{RX}px;top:{LY - LH / 2}px;width:{RW}px;height:{LH}px;box-sizing:border-box;'
  f'border-color:{_rgba(AMBER, .5)};padding:20px 24px;display:flex;flex-direction:column;justify-content:center;gap:12px;opacity:0;z-index:5">'
  f'<div style="display:flex;align-items:center;gap:14px">{icon("folder-plus", 40, AMBER, 2)}<span class="lbl" style="font-size:26px">Landing folder, ready</span></div>'
  f'<span class="mono" style="font-size:19px;color:{_rgba(AMBER, .95)}">Programs/Hot Work/Templates/</span>'
  f'<div style="display:flex;align-items:center;gap:10px">{icon("file-text", 22, INK2, 2)}'
  f'<span class="mono" style="font-size:18px;color:{INK2};font-variant-ligatures:none">_GENERATED-NOTICE-&lt;finding&gt;.md</span></div></div>')
A(f'<div class="box" id="qq" data-box style="left:{RX}px;top:{QY - QH / 2}px;width:{RW}px;height:{QH}px;box-sizing:border-box;'
  f'border-color:{_rgba(GOLD, .5)};padding:0 24px;display:flex;align-items:center;gap:16px;opacity:0;z-index:5">'
  f'{icon("message-circle-question", 40, GOLD, 2)}<div style="display:flex;flex-direction:column;gap:6px">'
  f'<span class="lbl" style="font-size:26px">Question queue</span>'
  f'<span class="sub" style="font-size:20px">A site fact for you to answer</span></div></div>')
A(wdot("dot", LBLUE, z=9, size=20))

c.add(f'<div class="a" id="grp" style="left:0;top:0;width:{W}px;height:{H}px">{"".join(parts)}</div>')

# ---------------------------------------------------------------- timeline
setp(tk, "#grp", 0, f"x:{OFF1:.0f}")
fin(tk, "#ex", 0.1, 0.5, scale=0.9)
draw(tk, "#le", 0.5, 0.35); fin(tk, "#leh", 0.8, 0.15)
fin(tk, "#ns", 0.6, 0.45, scale=0.6); fin(tk, "#nsL", 0.7, 0.4, y=8)
tk.add(f"tl.set('#dot',{{opacity:1}},1.0);")
ride(tk, "#dot", f"M{EX + EW / 2},{CY} L{SXN},{CY}", 1.0, 0.8, "power1.inOut")
tk.add(f"tl.set('#dot',{{opacity:0}},1.8);")
tk.add(f"tl.fromTo('#gs',{{opacity:0}},{{opacity:1,duration:0.3,yoyo:true,repeat:1,repeatDelay:0.2,immediateRender:false}},1.65);")
for i, (k, *_r) in enumerate(ST):
    draw(tk, f"#f{k}", 2.0 + 0.04 * i, 0.4)
    fin(tk, f"#c{k}", 2.2 + 0.05 * i, 0.35, x=-10)
fin(tk, "#nb", 2.8, 0.4, y=8)
c.mark(3.6, "Seven statuses, never pass or fail")

t = 3.9
to(tk, "#grp", t, 0.6, f"x:{OFF2:.0f}")
for i, k in enumerate(("corp", "notloc", "unres")):
    draw(tk, f"#o{k}", t + 0.6 + 0.15 * i, 0.5); fin(tk, f"#o{k}h", t + 1.05 + 0.15 * i, 0.15)
fin(tk, "#land", t + 0.9, 0.45, x=-16); fin(tk, "#qq", t + 1.2, 0.45, x=-16)
for k, rgb in (("notloc", "251,191,36"), ("corp", "167,139,250"), ("unres", "245,158,11")):
    tk.add(f"tl.fromTo('#c{k}',{{boxShadow:'0 0 0 0 rgba({rgb},0)'}},{{boxShadow:'0 0 26px 2px rgba({rgb},.55)',duration:0.35,yoyo:true,repeat:1,immediateRender:false}},{t + 0.6:.3f});")
c.dur = round(t + 2.6, 2)
c.mark(c.dur, "Missing: a landing folder; unsure: a question")

if __name__ == "__main__":
    c.main()
