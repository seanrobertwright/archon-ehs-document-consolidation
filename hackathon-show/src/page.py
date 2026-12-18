"""Page writer for the inserts: one HyperFrames project per insert (index.html + fonts + images), render, snapshot."""
import json, os, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fac  # noqa: E402

HFV = os.environ.get("HYPERFRAMES_VERSION", "0.9.107")
W, H, FPS, XF = 1920, 1080, 60, 0.35


class Tk:
    """Insert-relative timeline collector (times are seconds from the insert start)."""
    def __init__(self, t0=0.0, at=None):
        self.t0, self.W, self.H, self.js, self._at = t0, W, H, [], at
    def add(self, s): self.js.append(s)
    def at(self, phrase, after=None, end=False):
        return self._at(phrase, (after + self.t0) if after is not None else self.t0 - 0.5, end) - self.t0


CSS = f"""*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:{W}px;height:{H}px;overflow:hidden;background:#07090F}}
#root{{position:relative;width:{W}px;height:{H}px;overflow:hidden;background:#07090F;font-family:Inter,sans-serif}}
.scene{{position:absolute;inset:0;opacity:0;overflow:hidden;color:{fac.INK}}}
.cam0{{position:absolute;left:0;top:0;transform:translate({W // 2}px,{H // 2}px)}}
.camz,.camc{{position:absolute;left:0;top:0;transform-origin:0 0}}
"""


def write(proj, name, scenes, tk, dur, images=(), extra_css=""):
    """scenes: [(sid, t_start, html, hard)]; hard=True cuts in (articles), else 0.35 s crossfade."""
    os.makedirs(proj, exist_ok=True)
    shutil.copytree(os.path.join(HERE, "fonts"), os.path.join(proj, "fonts"), dirs_exist_ok=True)
    for src in images:
        shutil.copy(src, os.path.join(proj, os.path.basename(src)))
    body = []
    for k, (sid, ts, htm, hard) in enumerate(scenes):
        body.append(htm)
        if k == 0: tk.add(f"tl.set('#{sid}',{{opacity:1}},0);")
        elif hard:
            tk.add(f"tl.set('#{sid}',{{opacity:1}},{ts:.3f});tl.set('#{scenes[k - 1][0]}',{{opacity:0}},{ts:.3f});")
        else:
            tk.add(f"tl.fromTo('#{sid}',{{opacity:0}},{{opacity:1,duration:{XF},ease:'none',immediateRender:false}},{ts:.3f});")
            tk.add(f"tl.set('#{scenes[k - 1][0]}',{{opacity:0}},{ts + XF + 0.02:.3f});")
    tk.add(f"tl.set({{}},{{}},{dur:.3f});")
    page = f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}{fac.CSS}{extra_css}</style>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/MotionPathPlugin.min.js"></script></head><body>
<div id="root" data-composition-id="{name}" data-start="0" data-duration="{dur}" data-width="{W}" data-height="{H}">
{chr(10).join(body)}
</div><script>gsap.registerPlugin(MotionPathPlugin);window.__timelines=window.__timelines||{{}};gsap.config({{force3D:true}});var tl=gsap.timeline({{paused:true}});
{chr(10).join(tk.js)}
window.__timelines["{name}"]=tl;</script></body></html>"""
    open(os.path.join(proj, "index.html"), "w", encoding="utf-8").write(page)
    json.dump({"id": name, "name": name}, open(os.path.join(proj, "meta.json"), "w"))
    return proj


def npx(args, cwd):
    return subprocess.run(f'npx -y hyperframes@{HFV} {args}', cwd=cwd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace")


def snapshot(proj, times, outdir):
    os.makedirs(outdir, exist_ok=True)
    r = npx(f'snapshot . --at {",".join(f"{t:.2f}" for t in times)} --no-end --output "{outdir}"', proj)
    if r.returncode: print(r.stdout[-1500:], r.stderr[-1500:])
    return r


def render(proj, out, quality="standard"):
    if os.path.exists(out): os.remove(out)
    r = npx(f'render . --fps {FPS} --quality {quality} --output "{out}"', proj)
    open(out + ".log", "w", encoding="utf-8").write(r.stdout + r.stderr)
    if not os.path.exists(out): raise SystemExit(f"render failed: {out}\n{(r.stdout + r.stderr)[-2000:]}")
    return out
