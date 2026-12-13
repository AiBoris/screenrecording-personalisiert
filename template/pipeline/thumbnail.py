"""
Preview image and GIF for one finished video, so a link to it stands out. Free, local.

  .venv/bin/python pipeline/thumbnail.py <lead> [--text "Für Lisa"] [--at 1.2] [--stub]

Takes a frame from the avatar intro of out/<lead>/final.mp4 (default 1.2 s in), puts a play
button on it and, if given, one short line of text. Writes
  out/<lead>/thumbnail.jpg   1280x720, for a page, a message or a link preview
  out/<lead>/preview.gif     the first seconds, 480 px wide, looping, under 2 MB, for e-mails
                             (a GIF in an e-mail has to be hosted somewhere and linked to the video)
--stub uses out/<lead>/stub/final-join/final-join-stub.mp4 for a free test.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead  # noqa: E402
from composite import run  # noqa: E402

GIF_MAX = 2 * 1024 * 1024
FONT_CANDIDATES = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                   "/System/Library/Fonts/Helvetica.ttc",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def font(size):
    for f in FONT_CANDIDATES:
        if Path(f).is_file():
            try:
                return ImageFont.truetype(f, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def play_layer(size, text=None):
    """Transparent layer: a round play button in the middle, optional text line below it."""
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    r = int(h * 0.11)
    cx, cy = w // 2, h // 2
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(0, 0, 0, 150))
    t = int(r * 0.45)
    d.polygon([(cx - t * 0.7, cy - t), (cx - t * 0.7, cy + t), (cx + t * 1.1, cy)],
              fill=(255, 255, 255, 240))
    if text:
        f = font(int(h * 0.075))
        box = d.textbbox((0, 0), text, font=f)
        tw, th = box[2] - box[0], box[3] - box[1]
        pad = int(h * 0.025)
        y = cy + r + int(h * 0.06)
        d.rounded_rectangle([cx - tw // 2 - pad * 2, y - pad, cx + tw // 2 + pad * 2,
                             y + th + pad * 2], radius=pad * 2, fill=(0, 0, 0, 150))
        d.text((cx - tw // 2 - box[0], y + pad // 2 - box[1] + pad // 2), text,
               font=f, fill=(255, 255, 255, 255))
    return layer


def make_gif(video, out, text, tmp, seconds=3.0):
    frames_dir = Path(tmp) / "gif"
    frames_dir.mkdir()
    for width, fps in ((480, 12), (400, 10), (320, 8)):
        for f in frames_dir.glob("*.png"):
            f.unlink()
        run(["ffmpeg", "-y", "-v", "error", "-t", "%.2f" % seconds, "-i", str(video),
             "-vf", "fps=%d,scale=%d:-2:flags=lanczos" % (fps, width),
             str(frames_dir / "f%03d.png")], "Extracting GIF frames")
        frames = [Image.open(p).convert("RGBA") for p in sorted(frames_dir.glob("f*.png"))]
        if not frames:
            lead._fail("No frames for the GIF from %s." % video)
        layer = play_layer(frames[0].size, text)
        merged = [Image.alpha_composite(fr, layer).convert("RGB")
                  .quantize(colors=128, method=Image.MEDIANCUT, dither=Image.FLOYDSTEINBERG)
                  for fr in frames]
        merged[0].save(out, save_all=True, append_images=merged[1:], loop=0,
                       duration=int(1000 / fps), optimize=True)
        if out.stat().st_size <= GIF_MAX:
            return width, out.stat().st_size
    return width, out.stat().st_size


def main(argv):
    args, text, at, stub = [], None, 1.2, False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--text" and i + 1 < len(argv):
            text, i = argv[i + 1], i + 2
        elif a == "--at" and i + 1 < len(argv):
            at, i = float(argv[i + 1]), i + 2
        elif a == "--stub":
            stub, i = True, i + 1
        else:
            args.append(a)
            i += 1
    if len(args) != 1:
        sys.exit('Usage: python pipeline/thumbnail.py <lead> [--text "Für Lisa"] [--at 1.2] [--stub]')
    name = args[0]
    p = lead.paths(name)
    video = (p["base"] / "stub" / "final-join" / "final-join-stub.mp4") if stub else p["final"]
    if not video.is_file():
        lead._fail("%s not found. Join the video first (final_join.py)." % video)
    out_dir = p["base"] / ("stub" if stub else "")
    with tempfile.TemporaryDirectory() as tmp:
        still = Path(tmp) / "still.png"
        run(["ffmpeg", "-y", "-v", "error", "-ss", "%.2f" % at, "-i", str(video),
             "-frames:v", "1", "-vf", "scale=1280:720:force_original_aspect_ratio=increase,"
             "crop=1280:720", str(still)], "Grabbing the frame")
        img = Image.open(still).convert("RGBA")
        thumb = Image.alpha_composite(img, play_layer(img.size, text)).convert("RGB")
        thumb_path = out_dir / "thumbnail.jpg"
        thumb.save(thumb_path, quality=88)
        gif_path = out_dir / "preview.gif"
        width, size = make_gif(video, gif_path, text, tmp)
    print("[OK] %s" % thumb_path)
    print("[OK] %s  %d px wide, %.2f MB%s" % (gif_path, width, size / 1048576.0,
                                             "  (over 2 MB)" if size > GIF_MAX else ""))


if __name__ == "__main__":
    main(sys.argv[1:])
