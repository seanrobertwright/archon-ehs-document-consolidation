# EHS workflow explainer

Animated explainers for the EHS document consolidation workflow, made for a Dynamous mini
hackathon with the `explainer-animations` Claude Code skill. The home screen is a clickable map of
the workflow, every animation pauses at each step until you press Space, and a presenter view on a
second screen shows the speaker notes.

| Animation | What it shows | Video |
|---|---|---|
| The map | The whole workflow: your folders, the unattended run, the optional AI judge, the candidate and the separate owner gate to Master | [01-map.mp4](out/01-map.mp4) |
| Many copies become one | The same file in four places becomes one verified copy, with every source path kept, filed by program and linked to its records and a finding | [02-one-copy.mp4](out/02-one-copy.mp4) |
| The AI only judges | A script opens a batch, a model with no tools judges it, a script stores an unapproved suggestion; restricted items never leave the queue | [03-ai-loop.mp4](out/03-ai-loop.mp4) |
| Gaps: coverage, not compliance | An expected document gets one of seven statuses; a missing one gets a landing folder, an unknown site fact becomes a question | [04-gap-screen.mp4](out/04-gap-screen.mp4) |
| You accept, separately | The run ends on its own; you accept a run ID and digest, every file is re-verified, and Master is swapped with a backup | [05-accept-gate.mp4](out/05-accept-gate.mp4) |

[out/reel.mp4](out/reel.mp4) joins all five, and [out/reel.gif](out/reel.gif) is its looping
preview. On GitHub, download a video from its file page to watch it.

## Present the show

The live version is the **Website** link in the repository's About panel. To present offline you
need Python 3 and a Chromium-based browser.

1. Run `present/START-PRESENTING.bat` on Windows, or `present/start-presenting.sh` elsewhere. It
   serves the pages on `http://127.0.0.1:8917` and opens the home page and the presenter view.
2. Put the home page on the shared screen in full screen (F11) and the presenter view on your own.
3. Click a part of the map to open its animation.

| Key | Action |
|---|---|
| Space | Play the next step |
| N / P | Next or previous animation |
| M or Esc | Back to the map |
| G | Every animation as a grid |

The speaker notes come from [outline.md](outline.md). They are suggestions written from the
animations; replace them with your own words.

## Change the animations

Each animation is one Python file in [src](src), such as `a02_one_copy.py`. Rebuilding also needs
Node 18 or later, Pillow, and Playwright with Chromium for the checks. From `src`:

```sh
python a02_one_copy.py --audit --snap beats   # rebuild the page, check the layout, save a frame per stop
node deepcheck.mjs 02-one-copy                 # check drawn text, lines and padding
python build_show.py                           # rebuild the map, grid and presenter view
python a02_one_copy.py --render                # re-render the MP4 backup into out/
python ../make_reel.py                         # rebuild out/reel.mp4 and out/reel.gif (needs ffmpeg)
```

On Windows, set `PYTHONIOENCODING=utf-8` first. The presenting order is in
[ORDER.txt](ORDER.txt) and the map's clickable parts are in [show.json](show.json). Pushing a
change under `present/` to `main` republishes the live site.

Facts in the animations come from this repository's workflow definitions, engine code and
[validation results](../docs/validation-results.md). The hot work and fire watch example is
illustrative.
