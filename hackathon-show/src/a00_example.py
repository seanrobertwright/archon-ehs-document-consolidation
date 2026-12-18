"""00 Example: one change goes through review. Copy this file to start a new animation (aNN_slug.py, name "NN-slug"),
then delete nothing: just leave the example out of ORDER.txt (it is not in the show unless you add it).

The patterns every animation uses:
  1. Geometry first: every position is a constant or computed from constants (centres(), tw()), never placed by eye.
  2. HTML parts: nodes, labels, an SVG layer for lines and arrowheads, the moving dot. Everything starts at opacity 0.
  3. The timeline: things come in on fin()/draw(), the dot rides a path, c.mark(t, label) makes a stop.
  4. Few stops (2-3 for a concept picture). The finished picture carries the whole story.
Run:  python a00_example.py --audit --snap beats   then   node deepcheck.mjs 00-example"""
from kit import *  # noqa: F401,F403
from kit import Comp, tw, centres, node, glow_el, line_el, _rgba

c = Comp("00-example", "One change goes through review", "Part 1", "", "A change is written, reviewed, sent back once, then shipped")
tk = c.tk; A = c.add

# ---------------------------------------------------------------- geometry (one source of truth)
TY = 500; RS = 52                                       # the track's y and the station radius
KEYS = ["write", "review", "ship"]
LAB = {"write": ("Write", "pencil", PURPLE), "review": ("Review", "shield-check", CORAL), "ship": ("Ship", "rocket", GREEN)}
X = dict(zip(KEYS, centres(len(KEYS), W / 2, 420)))     # three stations, centred on the canvas, 420 apart
ARC_TOP = TY - 190                                      # the send-back arc's height

# ---------------------------------------------------------------- html
svg = []
for i, (a, b) in enumerate(zip(KEYS, KEYS[1:])):        # the track, node edge to node edge
    svg.append(line_el(f"tr{i}", f"M{X[a] + RS + 14},{TY} L{X[b] - RS - 18},{TY}", _rgba(SLATE, .7), 4))
    svg.append(arrowhead(f"tr{i}h", X[b] - RS - 16, TY, 0, _rgba(SLATE, .9), 16))
back = f"M{X['review'] - 20},{TY - RS - 12} C{X['review'] - 60},{ARC_TOP} {X['write'] + 60},{ARC_TOP} {X['write'] + 20},{TY - RS - 14}"
svg.append(line_el("sb", back, CORAL, 4)); svg.append(arrowhead("sbh", X["write"] + 22, TY - RS - 12, 115, CORAL, 16))
A(f'<svg class="a" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="left:0;top:0;overflow:visible;z-index:3">{"".join(svg)}</svg>')
for k in KEYS:
    lab, ic, col = LAB[k]
    A(glow_el(f"g{k}", X[k], TY, 120, col))
    A(node(f"n{k}", X[k], TY, RS, ic, col, lab, size=30, lab_w=240))
sbw = tw("Sent back", 26, 600) + 40                      # a label sized to its text, centred over the arc
A(f'<div class="a" id="sbL" style="left:{(X["write"] + X["review"]) / 2 - sbw / 2:.0f}px;top:{ARC_TOP - 6}px;width:{sbw}px;text-align:center;'
  f'font:600 26px Inter;color:{CORAL};opacity:0">Sent back</div>')
A(f'<div class="cap" id="cap" style="left:0;width:{W}px;top:{TY + 230}px;text-align:center;opacity:0">Every change gets a second pair of eyes before it ships</div>')
A(wdot("dot", LBLUE, z=9, size=22))

# ---------------------------------------------------------------- timeline
def glow(gid, t):
    tk.add(f"tl.fromTo('#{gid}',{{opacity:0}},{{opacity:1,duration:0.3,yoyo:true,repeat:1,repeatDelay:0.25,immediateRender:false}},{t:.3f});")

# step 1: the stations and the track come in together (a concept: fast, no order to remember)
for i, k in enumerate(KEYS):
    fin(tk, f"#n{k}", 0.2 + 0.12 * i, 0.45, scale=0.6); fin(tk, f"#n{k}L", 0.3 + 0.12 * i, 0.4, y=10)
for i in range(len(KEYS) - 1):
    draw(tk, f"#tr{i}", 0.6 + 0.15 * i, 0.4); fin(tk, f"#tr{i}h", 0.95 + 0.15 * i, 0.15)
c.mark(1.8, "Write, review, ship")

# step 2: one change rides through, is sent back once, then ships; the arc and caption stay for the final picture
t = 2.2
fac_path = lambda pts: "M" + " L".join(f"{x:.0f},{y:.0f}" for x, y in pts)
tk.add(f"tl.set('#dot',{{opacity:1}},{t:.3f});")
ride(tk, "#dot", fac_path([(X["write"], TY), (X["review"], TY)]), t, 1.0, "power1.inOut"); glow("greview", t + 0.85)
t += 1.4
draw(tk, "#sb", t, 0.6); fin(tk, "#sbh", t + 0.5, 0.15); fin(tk, "#sbL", t + 0.3, 0.4, y=8)
back_ride = f"M{X['review']},{TY} C{X['review'] - 60},{ARC_TOP} {X['write'] + 60},{ARC_TOP} {X['write']},{TY}"   # centre to centre: the dot hides under the nodes
ride(tk, "#dot", back_ride, t, 1.1, "power1.inOut"); glow("gwrite", t + 1.0)
t += 1.6
ride(tk, "#dot", fac_path([(X["write"], TY), (X["review"], TY), (X["ship"], TY)]), t, 1.6, "power1.inOut")
glow("greview", t + 0.7); glow("gship", t + 1.45)
fout(tk, "#dot", t + 1.7, 0.3)
fin(tk, "#cap", t + 1.6, 0.5, y=10)
c.dur = round(t + 2.4, 2)
c.mark(c.dur, "Sent back once, then shipped")

if __name__ == "__main__":
    c.main()
