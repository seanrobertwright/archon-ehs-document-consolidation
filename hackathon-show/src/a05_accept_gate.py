"""05 The acceptance gate: the run never waits for you; promotion is a separate owner action.
Facts (ehs-document-consolidation.yaml publish/blocked/summary, ehs-release-accept.yaml, .shared/ehs/release.py accept/reject):
- The run ends candidate, partial (clearly qualified) or blocked (cancelled; nothing promoted).
- ehs-release-accept takes the run id, the manifest digest, the decision and a human owner id; verify re-checks every
  file against the manifest; on accept it pauses for approval in the attention queue (confirm), then act runs.
- accept: refuses if Master changed after the candidate was built, keeps an accepted snapshot, backs up Master,
  swaps it and moves the CURRENT.json pointer. reject: records the reason; Master is untouched."""
from kit import *  # noqa: F401,F403
from kit import Comp, tw, centres, node, glow_el, line_el, _rgba

c = Comp("05-accept-gate", "You accept, separately", "The workflow", "",
         "The run ends on its own; you accept a run id and digest, it re-verifies, asks once, then swaps Master")
tk = c.tk; parts = []; A = parts.append

# ---------------------------------------------------------------- geometry
CY = 560
RX, RR = 190, 56                                  # the unattended run
KX, KW, KH = 340, 330, 64                         # outcome chips
OUT = [("cand", "Candidate", GREEN, "circle-check"), ("part", "Partial, qualified", AMBER, "circle-alert"),
       ("blk", "Blocked, cancelled", RED, "octagon-x")]
KY = dict(zip([k for k, *_r in OUT], centres(3, CY, KH + 30)))
OX, ORR = 830, 50                                 # you decide
VX, VR = 1060, 48                                 # re-verify
AX, AY, AR = 1270, CY - 150, 44                   # approve in the attention queue
CX, CW = 1420, 420                                # right-hand cards
ACH = 230; ACY = AY                               # accept card
RJH = 110; RJY = CY + 170                         # reject card
SPAN1 = (RX - RR - 40, KX + KW); SPAN2 = (RX - RR - 40, AX + 140); SPAN3 = (RX - RR - 40, CX + CW)
OFF = [W / 2 - sum(s) / 2 for s in (SPAN1, SPAN2, SPAN3)]

# ---------------------------------------------------------------- html
svg = []
def P(pid, d, col, w=3, head=None):
    svg.append(line_el(pid, d, col, w))
    if head: svg.append(arrowhead(pid + "h", *head, col, 13))
for k, _l, col, _i in OUT:
    x0, x1, y1 = RX + RR + 12, KX - 14, KY[k]
    P(f"r{k}", f"M{x0},{CY} C{x0 + 40},{CY} {x1 - 40},{y1} {x1},{y1}", _rgba(col, .75), 3, (x1 + 2, y1, 0))
for k in ("cand", "part"):
    x0, x1 = KX + KW + 12, OX - ORR - 14; y0 = KY[k]; y1 = CY + (-14 if k == "cand" else 14)
    P(f"o{k}", f"M{x0},{y0} C{x0 + 60},{y0} {x1 - 60},{y1} {x1},{y1}", _rgba(GOLD, .8), 3, (x1 + 2, y1, 0))
P("ov", f"M{OX + ORR + 12},{CY} L{VX - VR - 14},{CY}", _rgba(GOLD, .85), 3, (VX - VR - 12, CY, 0))
P("va", f"M{VX + VR + 6},{CY - 20} C{VX + 90},{CY - 60} {AX - 20},{AY + 80} {AX - 6},{AY + AR + 14}", GREEN, 3, (AX - 4, AY + AR + 12, -70))
P("ac", f"M{AX + AR + 12},{AY} L{CX - 14},{AY}", GREEN, 3, (CX - 12, AY, 0))
P("vr", f"M{VX + VR + 6},{CY + 20} C{VX + 100},{CY + 80} {CX - 120},{RJY} {CX - 14},{RJY}", _rgba(SLATE, .9), 3, (CX - 12, RJY, 0))
A(f'<svg class="a" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="left:0;top:0;overflow:visible;z-index:3">{"".join(svg)}</svg>')

A(glow_el("grun", RX, CY, 110, LBLUE)); A(node("nrun", RX, CY, RR, "bot", LBLUE, "The run ends", size=23, lab_w=200))
for k, lab, col, ic in OUT:
    A(f'<div class="a" id="k{k}" style="left:{KX}px;top:{KY[k] - KH / 2}px;width:{KW}px;height:{KH}px;box-sizing:border-box;border-radius:14px;'
      f'background:#13203A;border:2px solid {_rgba(col, .6)};display:flex;align-items:center;gap:14px;padding:0 20px;opacity:0;z-index:5">'
      f'{icon(ic, 30, col, 2)}<span class="lbl" style="font-size:24px;font-weight:600">{esc(lab)}</span></div>')
nc = "Nothing waits for you"
A(f'<div class="cap" id="nc" style="left:{KX}px;top:{KY["blk"] + KH / 2 + 18}px;width:{KW}px;text-align:center;opacity:0">{nc}</div>')

A(glow_el("gyou", OX, CY, 100, GOLD)); A(node("nyou", OX, CY, ORR, "user-round", GOLD, "You decide", size=23, lab_w=200, sub="Run ID and digest"))
A(glow_el("gver", VX, CY, 100, TEAL)); A(node("nver", VX, CY, VR, "shield-check", TEAL, "Re-verify", size=23, lab_w=180, sub="Every file"))
A(glow_el("gapp", AX, AY, 90, GREEN)); A(node("napp", AX, AY, AR, "bell-ring", GREEN, None))
al = "Approve once"
A(f'<div class="a lbl" id="nappL" style="left:{AX - 130}px;top:{AY - AR - 44}px;width:260px;text-align:center;font-size:23px;opacity:0">{al}</div>')

rows = [("camera", "Snapshot kept"), ("git-compare", "Checks Master is unchanged"), ("folder-sync", "Master swapped, backup kept")]
rh = "".join(f'<div style="display:flex;align-items:center;gap:14px">{icon(ic, 26, GREEN, 2)}<span class="lbl" style="font-size:21px;font-weight:600">{esc(t)}</span></div>' for ic, t in rows)
A(f'<div class="box" id="acc" data-box style="left:{CX}px;top:{ACY - ACH / 2}px;width:{CW}px;height:{ACH}px;box-sizing:border-box;border-color:{_rgba(GREEN, .5)};'
  f'padding:0 26px;display:flex;flex-direction:column;justify-content:center;gap:16px;opacity:0;z-index:5">'
  f'<span class="lbl" style="font-size:26px;color:#86EFAC">Accept</span>{rh}</div>')
A(f'<div class="box" id="rej" data-box style="left:{CX}px;top:{RJY - RJH / 2}px;width:{CW}px;height:{RJH}px;box-sizing:border-box;border-color:{_rgba(SLATE, .5)};'
  f'padding:0 26px;display:flex;flex-direction:column;justify-content:center;gap:8px;opacity:0;z-index:5">'
  f'<span class="lbl" style="font-size:26px;color:{INK2}">Reject</span>'
  f'<span class="sub" style="font-size:21px">Reason recorded, Master untouched</span></div>')
A(wdot("dot", GOLD, z=9, size=20))

c.add(f'<div class="a" id="grp" style="left:0;top:0;width:{W}px;height:{H}px">{"".join(parts)}</div>')

# ---------------------------------------------------------------- timeline
def glow(gid, t):
    tk.add(f"tl.fromTo('#{gid}',{{opacity:0}},{{opacity:1,duration:0.3,yoyo:true,repeat:1,repeatDelay:0.2,immediateRender:false}},{t:.3f});")

setp(tk, "#grp", 0, f"x:{OFF[0]:.0f},y:-45")   # step 1 has nothing above the chips: lift it to centre
fin(tk, "#nrun", 0.1, 0.45, scale=0.6); fin(tk, "#nrunL", 0.2, 0.4, y=8)
for i, (k, *_r) in enumerate(OUT):
    draw(tk, f"#r{k}", 0.5 + 0.1 * i, 0.4); fin(tk, f"#r{k}h", 0.85 + 0.1 * i, 0.15)
    fin(tk, f"#k{k}", 0.7 + 0.1 * i, 0.4, x=-12)
fin(tk, "#nc", 1.3, 0.4, y=8)
c.mark(2.2, "The run ends: candidate, partial or blocked")

# step 2: slide; you give the run id and digest, everything is re-verified, you approve once
t = 2.5
to(tk, "#grp", t, 0.6, f"x:{OFF[1]:.0f},y:0")
for i, k in enumerate(("cand", "part")):
    draw(tk, f"#o{k}", t + 0.5 + 0.1 * i, 0.45); fin(tk, f"#o{k}h", t + 0.9 + 0.1 * i, 0.15)
fin(tk, "#nyou", t + 0.7, 0.45, scale=0.6); fin(tk, "#nyouL", t + 0.8, 0.4, y=8); fin(tk, "#nyouS", t + 0.9, 0.4, y=8)
draw(tk, "#ov", t + 1.1, 0.35); fin(tk, "#ovh", t + 1.4, 0.15)
fin(tk, "#nver", t + 1.2, 0.45, scale=0.6); fin(tk, "#nverL", t + 1.3, 0.4, y=8); fin(tk, "#nverS", t + 1.4, 0.4, y=8)
draw(tk, "#va", t + 1.5, 0.45); fin(tk, "#vah", t + 1.9, 0.15)
fin(tk, "#napp", t + 1.7, 0.45, scale=0.6); fin(tk, "#nappL", t + 1.8, 0.4, y=8)
tk.add(f"tl.set('#dot',{{opacity:1}},{t + 2.2:.3f});")
ride(tk, "#dot", f"M{KX + KW / 2},{KY['cand']} L{KX + KW + 12},{KY['cand']} C{KX + KW + 72},{KY['cand']} {OX - 124},{CY - 14} {OX},{CY} L{VX},{CY}", t + 2.2, 1.6, "power1.inOut")
glow("gyou", t + 2.9); glow("gver", t + 3.6)
ride(tk, "#dot", f"M{VX},{CY} C{VX + 90},{CY - 60} {AX - 20},{AY + 80} {AX},{AY}", t + 3.9, 0.8, "power1.inOut")
glow("gapp", t + 4.6)
tk.add(f"tl.set('#dot',{{opacity:0}},{t + 4.75:.3f});")
c.mark(t + 5.5, "You decide; it re-verifies and asks once")

# step 3: slide; accept swaps Master safely, reject leaves it untouched
t = t + 5.8
to(tk, "#grp", t, 0.6, f"x:{OFF[2]:.0f}")
draw(tk, "#ac", t + 0.6, 0.35); fin(tk, "#ach", t + 0.9, 0.15); fin(tk, "#acc", t + 0.8, 0.45, x=-16)
draw(tk, "#vr", t + 1.1, 0.5); fin(tk, "#vrh", t + 1.55, 0.15); fin(tk, "#rej", t + 1.4, 0.45, x=-16)
tk.add(f"tl.fromTo('#acc',{{boxShadow:'0 0 0 0 rgba(74,222,128,0)'}},{{boxShadow:'0 0 34px 3px rgba(74,222,128,.5)',duration:0.35,yoyo:true,repeat:1,immediateRender:false}},{t + 1.4:.3f});")
c.dur = round(t + 2.8, 2)
c.mark(c.dur, "Accept swaps Master safely; reject changes nothing")

if __name__ == "__main__":
    c.main()
