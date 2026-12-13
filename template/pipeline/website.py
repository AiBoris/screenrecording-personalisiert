"""
The recipient's own website as a section of the video. Free and local: Chrome takes a
screenshot, ffmpeg turns it into a slow camera move, optionally with your product placed on it.

  .venv/bin/python pipeline/website.py <lead> <url>             screenshot with Chrome, then the clip
  .venv/bin/python pipeline/website.py <lead> --image <file>    use your own screenshot instead
  .venv/bin/python pipeline/website.py <lead>                   rebuild the clip from the last screenshot

Output: out/<lead>/website/screenshot.png and out/<lead>/website/website.mp4.
In script.json the section is {"moment": "website", "text": "..."}; it is cut to its voice
like any moment (edit.json needs no entry for it).

Optional in config.json:
  "website": {"seconds": 20,                      length of the clip (the cut trims it)
              "overlay": "aufnahme/overlay.png",  your product as a picture, e.g. a widget
              "overlay_position": "bottom-right", bottom-right | bottom-left | center
              "overlay_height": 0.55,             share of the frame height
              "overlay_at": 1.5}                  second at which the overlay fades in
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead  # noqa: E402
from composite import output_size, run  # noqa: E402

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "google-chrome", "chromium", "chromium-browser", "chrome",
]
SHOT_W, SHOT_H = 1600, 1000   # browser window: a typical laptop view of the site


def find_chrome():
    for c in CHROME_CANDIDATES:
        if Path(c).is_file() or shutil.which(c):
            return c
    lead._fail("No Chrome/Chromium found for the screenshot. Take one yourself and run "
               "website.py <lead> --image <file>.")


def screenshot(url, dest):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    with tempfile.TemporaryDirectory() as profile:
        cmd = [find_chrome(), "--headless=new", "--disable-gpu", "--hide-scrollbars",
               "--no-first-run", "--no-default-browser-check", "--user-data-dir=" + profile,
               "--window-size=%d,%d" % (SHOT_W, SHOT_H), "--virtual-time-budget=8000",
               "--screenshot=" + str(dest), url]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if not dest.is_file() or dest.stat().st_size < 5000:
        lead._fail("The screenshot of %s failed:\n%s\nTake one yourself and run "
                   "website.py <lead> --image <file>." % (url, proc.stderr[-800:]))


def build_clip(shot, overlay, cfg, target):
    w, h, fps = output_size()
    seconds = float(cfg.get("seconds", 20))
    frames = int(round(seconds * fps))
    # slow push-in: zoom from 1.0 to 1.06, rendered from a 4x upscale so it does not wobble
    zoom = ("scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,"
            "scale=%d:%d,zoompan=z='1+0.06*on/%d':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            ":d=%d:s=%dx%d:fps=%d,setsar=1"
            % (w, h, w, h, w * 4, h * 4, frames, frames, w, h, fps))
    inputs = ["-loop", "1", "-framerate", str(fps), "-i", str(shot)]
    if overlay:
        oh = int(h * float(cfg.get("overlay_height", 0.55))) // 2 * 2
        at = float(cfg.get("overlay_at", 1.5))
        margin = int(h * 0.05)
        pos = cfg.get("overlay_position", "bottom-right")
        xy = {"bottom-right": ("W-w-%d" % margin, "H-h-%d" % margin),
              "bottom-left": (str(margin), "H-h-%d" % margin),
              "center": ("(W-w)/2", "(H-h)/2")}.get(pos)
        if xy is None:
            lead._fail("website.overlay_position must be bottom-right, bottom-left or center.")
        inputs += ["-loop", "1", "-framerate", str(fps), "-i", str(overlay)]
        filt = ("[0:v]%s[bg];[1:v]scale=-2:%d,format=rgba,"
                "fade=t=in:st=%.2f:d=0.6:alpha=1[ov];[bg][ov]overlay=x=%s:y=%s:shortest=1,"
                "format=yuv420p[v]" % (zoom, oh, at, xy[0], xy[1]))
    else:
        filt = "[0:v]%s,format=yuv420p[v]" % zoom
    run(["ffmpeg", "-y", "-v", "error"] + inputs +
        ["-filter_complex", filt, "-map", "[v]", "-frames:v", str(frames), "-an",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-r", str(fps), str(target)], "Building the website clip")


def main(argv):
    if not argv or argv[0].startswith("--"):
        sys.exit("Usage: python pipeline/website.py <lead> [<url> | --image <file>]")
    name, rest = argv[0], argv[1:]
    lead.lead_file(name)
    out_dir = lead.OUT / name / "website"
    out_dir.mkdir(parents=True, exist_ok=True)
    shot = out_dir / "screenshot.png"
    if rest[:1] == ["--image"] and len(rest) == 2:
        src = Path(rest[1]).expanduser()
        if not src.is_file():
            lead._fail("%s not found." % src)
        run(["ffmpeg", "-y", "-v", "error", "-i", str(src), str(shot)], "Reading the image")
    elif len(rest) == 1:
        screenshot(rest[0], shot)
        print("[OK] screenshot %s" % shot)
    elif rest:
        sys.exit("Usage: python pipeline/website.py <lead> [<url> | --image <file>]")
    elif not shot.is_file():
        lead._fail("No screenshot yet. Give the URL: website.py %s <url>" % name)

    cfg = lead.config().get("website") or {}
    overlay = None
    if cfg.get("overlay"):
        overlay = lead.ROOT / cfg["overlay"]
        if not overlay.is_file():
            lead._fail("website.overlay %s not found." % overlay)
    target = out_dir / "website.mp4"
    build_clip(shot, overlay, cfg, target)
    print("[OK] %s%s" % (target, "  (with overlay %s)" % cfg["overlay"] if overlay else ""))
    print("Look at the screenshot: a cookie banner or pop-up in the way means a manual "
          "screenshot (--image) is better.")


if __name__ == "__main__":
    main(sys.argv[1:])
