"""01 The map: the whole EHS workflow, from the input folders to Master. The home screen; each part opens its animation.
Facts (archon-ehs-document-consolidation, ehs-document-consolidation.yaml and ehs-release-accept.yaml):
- Consolidation nodes in order: preflight, inventory, extract, classify, relate, gaps, layout, stage-copies, publish.
  Optional AI loops (ai-classify after classify, ai-gap-review after gaps) run only when hosted AI is approved.
- It runs unattended and ends with a candidate (dashboard, wiki, reports, manifest digest); it never promotes.
- Acceptance is the separate ehs-release-accept workflow: verify, approval in the attention queue, then act on Master."""
from kit import *  # noqa: F401,F403
from kit import Comp, tw, centres, node, glow_el, line_el, _rgba

c = Comp("01-map", "The map", "The workflow", "", "The whole workflow, from your folders to an accepted Master")
tk = c.tk; parts = []; A = parts.append   # everything goes in one #grp wrapper so step 1 can be centred

# ---------------------------------------------------------------- geometry
TY = 575; RS = 36
KEYS = ["preflight", "inventory", "extract", "classify", "relate", "gaps", "layout", "stage", "publish",
        "candidate", "accept", "master"]
LAB = {"preflight": ("Preflight", "list-checks", SLATE), "inventory": ("Inventory", "fingerprint", LBLUE),
       "extract": ("Extract", "file-text", LBLUE), "classify": ("Classify", "tags", PURPLE),
       "relate": ("Relate", "git-compare", PURPLE), "gaps": ("Gaps", "scan-search", AMBER),
       "layout": ("Layout", "layout-grid", TEAL), "stage": ("Stage", "copy", TEAL), "publish": ("Publish", "package-check", TEAL),
       "candidate": ("Candidate", "layout-dashboard", GREEN), "accept": ("You accept", "stamp", GOLD),
       "master": ("Master", "folder-open", GREEN)}
XS = [320 + 128 * i for i in range(9)]                      # the nine run stages
XS += [XS[-1] + 168, XS[-1] + 336, XS[-1] + 464]           # candidate sits between the two frames, then accept, master
# left edge (Your folders label) = XS[0] - 282, right edge (owner frame) = XS[-1] + 74: centred on 960
X = dict(zip(KEYS, XS))
INX = XS[0] - 74 - 128; IR = 26
INS = [("ilg", "Legacy drive", "hard-drive"), ("imd", "My Documents", "user-round"), ("ico", "Corporate", "building-2"), ("irc", "Records", "archive")]
IY = centres(len(INS), TY, 118)
AIX = X["relate"]; AIY = TY - 205; AIR = 32           # the optional AI judge, above classify..gaps
F1 = (X["preflight"] - 74, TY - 112, X["publish"] + 74, TY + 120)
F2 = (X["accept"] - 74, TY - 112, X["master"] + 74, TY + 120)

# ---------------------------------------------------------------- html
svg = []
for k, (iid, _l, _ic) in enumerate(INS):              # inputs -> preflight
    ex, ey = X["preflight"] - RS - 14, TY + (k - 1.5) * 16
    svg.append(line_el(f"c{iid}", f"M{INX + IR + 10},{IY[k]} C{INX + 80},{IY[k]} {ex - 50},{ey} {ex},{ey}", _rgba(LBLUE, .8), 3))
    svg.append(arrowhead(f"h{iid}", ex + 2, ey, 0, _rgba(LBLUE, .9), 13))
for i, (a, b) in enumerate(zip(KEYS, KEYS[1:])):      # the track
    col = _rgba(GOLD, .85) if b in ("accept", "master") else _rgba(SLATE, .65)
    svg.append(line_el(f"tr{i}", f"M{X[a] + RS + 9},{TY} L{X[b] - RS - 11},{TY}", col, 3))
    svg.append(arrowhead(f"tr{i}h", X[b] - RS - 9, TY, 0, col, 12))
# the AI judge: dashed down to classify and to gaps
for nm, k in (("aic", "classify"), ("aig", "gaps")):
    x1 = X[k]; y1 = TY - RS - 12
    svg.append(line_el(nm, f"M{AIX + (-1 if k == 'classify' else 1) * (AIR + 8)},{AIY + 10} Q{x1},{AIY + 10} {x1},{y1}", _rgba(PURPLE, .8), 3, dash="7 7"))
    svg.append(arrowhead(nm + "h", x1, y1 + 2, 90, _rgba(PURPLE, .9), 12))
A(f'<svg class="a" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="left:0;top:0;overflow:visible;z-index:3">{"".join(svg)}</svg>')

for fid, (x0, y0, x1, y1), col, title, ic in (("f1", F1, LBLUE, "Runs unattended, never promotes", "bot"),
                                             ("f2", F2, GOLD, "Owner action", "user-round")):
    A(f'<div class="a" id="{fid}" style="left:{x0}px;top:{y0}px;width:{x1 - x0}px;height:{y1 - y0}px;border-radius:24px;'
      f'border:2px dashed {_rgba(col, .4)};background:{_rgba(col, .04)};opacity:0"></div>')
    A(f'<div class="a" id="{fid}L" style="left:{x0 + 4}px;top:{y1 + 14}px;display:flex;align-items:center;gap:10px;opacity:0">'
      f'{icon(ic, 26, col, 2)}<span class="mono" style="font-size:21px;white-space:nowrap;color:{_rgba(col, .9)}">{esc(title)}</span></div>')

A(f'<div class="a lbl" id="inT" style="left:{INX - 80}px;top:{IY[0] - 92}px;width:160px;text-align:center;font-size:24px;color:{LBLUE};opacity:0">Your folders</div>')
for k, (iid, lab, ic) in enumerate(INS):
    A(node(iid, INX, IY[k], IR, ic, INK2, lab, size=19, lab_w=170, lab_dy=IR + 6))

LABW = 122
for k in KEYS:
    lab, ic, col = LAB[k]
    A(glow_el(f"g{k}", X[k], TY, 92, col))
    A(node(f"n{k}", X[k], TY, RS, ic, col, lab, size=21, lab_w=LABW))
A(glow_el("gai", AIX, AIY, 80, PURPLE))
A(node("nai", AIX, AIY, AIR, "bot", PURPLE, None))
ail = "AI judge, optional"
A(f'<div class="a lbl" id="naiL" style="left:{AIX - 150}px;top:{AIY - AIR - 40}px;width:300px;text-align:center;font-size:22px;color:#C4B5FD;opacity:0">{ail}</div>')
sub = "Dashboard,<br>wiki, reports"
A(f'<div class="a sub" id="candS" style="left:{X["candidate"] - 70}px;top:{TY + RS + 42}px;width:140px;text-align:center;'
  f'font-size:18px;white-space:normal;line-height:1.25;opacity:0">{sub}</div>')
A(wdot("dot", LBLUE, z=9, size=18))

c.add(f'<div class="a" id="grp" style="left:0;top:0;width:{W}px;height:{H}px">{"".join(parts)}</div>')
SHIFT1 = 152   # step 1 shows only the folders and the run: centre them, slide when the owner part arrives

# ---------------------------------------------------------------- timeline
setp(tk, "#grp", 0, f"x:{SHIFT1}")
def glow(gid, t):
    tk.add(f"tl.fromTo('#{gid}',{{opacity:0}},{{opacity:1,duration:0.25,yoyo:true,repeat:1,repeatDelay:0.15,immediateRender:false}},{t:.3f});")

fin(tk, "#inT", 0.1, 0.4)
for k, (iid, *_r) in enumerate(INS):
    fin(tk, f"#{iid}", 0.15 + 0.08 * k, 0.4, scale=0.6); fin(tk, f"#{iid}L", 0.2 + 0.08 * k, 0.35, y=8)
    draw(tk, f"#c{iid}", 0.6 + 0.08 * k, 0.5); fin(tk, f"#h{iid}", 1.05 + 0.08 * k, 0.15)
fin(tk, "#f1", 0.5, 0.5, scale=0.98); fin(tk, "#f1L", 0.9, 0.4, y=8)
RUN = KEYS[:KEYS.index("candidate") + 1]
for i, k in enumerate(RUN):
    fin(tk, f"#n{k}", 0.7 + 0.1 * i, 0.4, scale=0.6); fin(tk, f"#n{k}L", 0.75 + 0.1 * i, 0.35, y=8)
    if i: draw(tk, f"#tr{i - 1}", 0.75 + 0.1 * i, 0.25); fin(tk, f"#tr{i - 1}h", 0.95 + 0.1 * i, 0.12)
fin(tk, "#candS", 1.9, 0.4, y=8)
fin(tk, "#nai", 1.7, 0.4, scale=0.6); fin(tk, "#naiL", 1.8, 0.35)
draw(tk, "#aic", 1.9, 0.5); fin(tk, "#aich", 2.3, 0.12); draw(tk, "#aig", 2.0, 0.5); fin(tk, "#aigh", 2.4, 0.12)
# one item rides from a folder through the run to the candidate
t = 2.8
d = (f"M{INX},{IY[1]} C{INX + 80},{IY[1]} {X['preflight'] - 100},{TY} {X['preflight']},{TY} L{X['candidate']},{TY}")
tk.add(f"tl.set('#dot',{{opacity:1}},{t:.3f});")
dur = 3.4
ride(tk, "#dot", d, t, dur, "none")
L0 = (X["preflight"] - INX) * 1.08; LT = L0 + X["candidate"] - X["preflight"]
for k in RUN:
    glow(f"g{k}", t + dur * (L0 + X[k] - X["preflight"]) / LT - 0.12)
fout(tk, "#dot", t + dur, 0.2)
c.mark(t + dur + 0.7, "One unattended run, ends with a candidate")

# step 2: the owner action
t = t + dur + 1.0
to(tk, "#grp", t - 0.2, 0.6, "x:0")
fin(tk, "#f2", t + 0.3, 0.5, scale=0.98); fin(tk, "#f2L", t + 0.4, 0.4, y=8)
for i, k in enumerate(["accept", "master"]):
    j = KEYS.index(k)
    draw(tk, f"#tr{j - 1}", t + 0.3 + 0.5 * i, 0.3); fin(tk, f"#tr{j - 1}h", t + 0.55 + 0.5 * i, 0.12)
    fin(tk, f"#n{k}", t + 0.4 + 0.5 * i, 0.4, scale=0.6); fin(tk, f"#n{k}L", t + 0.45 + 0.5 * i, 0.35, y=8)
glow("gaccept", t + 1.4); glow("gmaster", t + 1.9)
c.dur = round(t + 2.8, 2)
c.mark(c.dur, "You accept; Master changes")

if __name__ == "__main__":
    c.main()
