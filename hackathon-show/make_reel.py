"""Join the rendered animations into out/reel.mp4 and make out/reel.gif for the README.

Run after re-rendering any animation:  python make_reel.py   (needs ffmpeg on PATH)
The order comes from ORDER.txt. The GIF is 960 px wide at 12 fps so it stays small enough for GitHub to show."""
import os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")


def names():
    with open(os.path.join(HERE, "ORDER.txt"), encoding="utf-8") as f:
        return [ln.split("|")[0].strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]


def main():
    clips = [os.path.join(OUT, n + ".mp4") for n in names()]
    missing = [c for c in clips if not os.path.isfile(c)]
    if missing:
        sys.exit("missing renders (run python src/aNN_slug.py --render): " + ", ".join(missing))
    fd, listing = tempfile.mkstemp(suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(f"file '{c.replace(os.sep, '/')}'\n" for c in clips)
        reel = os.path.join(OUT, "reel.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", reel], check=True)
    finally:
        os.remove(listing)
    gif = os.path.join(OUT, "reel.gif")
    vf = ("fps=12,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];"
          "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", reel, "-vf", vf, "-loop", "0", gif], check=True)
    mb = os.path.getsize(gif) / 1e6
    print(f"reel: {reel}\ngif:  {gif} ({mb:.1f} MB)")
    if mb > 10:
        print("warning: GitHub does not display images over 10 MB; lower the fps or width in this script")


if __name__ == "__main__":
    main()
