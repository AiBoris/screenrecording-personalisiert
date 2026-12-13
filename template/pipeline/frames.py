"""Contact sheets of the screen recording, to pick moment times.

Usage:
    python pipeline/frames.py                 # one frame every 2 s, 20 frames per sheet
    python pipeline/frames.py --every 5       # one frame every 5 s
    python pipeline/frames.py --around 42.5   # frames every 0.25 s from 2 s before to 2 s after

Output goes to out/_aufnahme/: sheet-01.jpg, sheet-02.jpg, ... or around-<sec>.jpg.
Every frame is labelled with its time, so cut points can be placed on a calm frame.
The recording itself is only read.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

import lead
from composite import probe_duration, require_tools

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    sys.exit("[ERROR] Pillow is missing. Install it with 'python3 -m pip install Pillow'.")

COLS, ROWS = 5, 4
CELL_W = 384
LABEL_H = 28
PAD = 6
SHEET_DIR = lead.OUT / "_aufnahme"


def _font(size):
    for candidate in ("/System/Library/Fonts/Supplemental/Arial.ttf",
                      "/System/Library/Fonts/Helvetica.ttc",
                      "/Library/Fonts/Arial.ttf",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def grab_frame(rec, t, target, cell_h):
    """Extract one frame at time t, scaled to the cell size."""
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", "%.3f" % t, "-i", str(rec),
         "-frames:v", "1",
         "-vf", "scale=%d:%d:force_original_aspect_ratio=decrease,"
                "pad=%d:%d:(ow-iw)/2:(oh-ih)/2" % (CELL_W, cell_h, CELL_W, cell_h),
         str(target)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return target.is_file() and target.stat().st_size > 0


def build_sheet(rec, times, target, cell_h, highlight=None):
    font = _font(18)
    rows = (len(times) + COLS - 1) // COLS
    sheet_w = COLS * CELL_W + (COLS + 1) * PAD
    sheet_h = rows * (cell_h + LABEL_H) + (rows + 1) * PAD
    sheet = Image.new("RGB", (sheet_w, sheet_h), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    with tempfile.TemporaryDirectory() as tmp:
        for i, t in enumerate(times):
            x = PAD + (i % COLS) * (CELL_W + PAD)
            y = PAD + (i // COLS) * (cell_h + LABEL_H + PAD)
            frame_file = Path(tmp) / ("f%03d.png" % i)
            if grab_frame(rec, t, frame_file, cell_h):
                with Image.open(frame_file) as im:
                    sheet.paste(im.convert("RGB"), (x, y))
            else:
                draw.rectangle([x, y, x + CELL_W - 1, y + cell_h - 1], fill=(60, 0, 0))
            if highlight is not None and abs(t - highlight) < 1e-6:
                draw.rectangle([x - 3, y - 3, x + CELL_W + 2, y + cell_h + 2],
                               outline=(255, 200, 0), width=3)
            draw.text((x + 4, y + cell_h + 4), lead.fmt_time(t), fill=(240, 240, 240),
                      font=font)
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target, "JPEG", quality=85)


def _num_arg(argv, flag):
    if flag not in argv:
        return None
    i = argv.index(flag)
    try:
        value = float(argv[i + 1])
    except (IndexError, ValueError):
        sys.exit("[ERROR] %s needs a number of seconds." % flag)
    if value < 0:
        sys.exit("[ERROR] %s must not be negative." % flag)
    return value


def main(argv):
    known = {"--every", "--around"}
    for a in argv:
        if a.startswith("--") and a not in known:
            sys.exit("Usage: python pipeline/frames.py [--every <s>] [--around <s>]")
    every = _num_arg(argv, "--every")
    around = _num_arg(argv, "--around")
    if every is not None and every <= 0:
        sys.exit("[ERROR] --every must be greater than 0.")

    require_tools()
    rec = lead.recording_path()
    duration = probe_duration(rec)
    w, h = _video_size(rec)
    cell_h = max(2, int(round(CELL_W * h / float(w))))
    last_t = max(0.0, duration - 0.05)  # keep seeks inside the stream

    if around is not None:
        if around > duration:
            sys.exit("[ERROR] --around %.2f is beyond the end of the recording (%.2fs)."
                     % (around, duration))
        times = []
        k = -8
        while k <= 8:
            t = around + k * 0.25
            if 0 <= t <= last_t:
                times.append(round(t, 3))
            k += 1
        target = SHEET_DIR / ("around-%s.jpg" % ("%g" % around))
        build_sheet(rec, times, target, cell_h, highlight=round(around, 3))
        print("[OK] %s (%s to %s, %d frames)" % (target, lead.fmt_time(times[0]),
                                                 lead.fmt_time(times[-1]), len(times)))
        return

    step = every if every is not None else 2.0
    times = []
    t = 0.0
    while t <= last_t + 1e-9:
        times.append(round(t, 3))
        t += step
    per_sheet = COLS * ROWS
    for old in SHEET_DIR.glob("sheet-*.jpg"):
        old.unlink()  # stale sheets from an earlier run would be misleading
    for n, first in enumerate(range(0, len(times), per_sheet), 1):
        chunk = times[first:first + per_sheet]
        target = SHEET_DIR / ("sheet-%02d.jpg" % n)
        build_sheet(rec, chunk, target, cell_h)
        print("[OK] %s  %s - %s" % (target, lead.fmt_time(chunk[0]), lead.fmt_time(chunk[-1])))


def _video_size(rec):
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(rec)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        w, h = proc.stdout.decode().strip().splitlines()[0].split("x")[:2]
        return int(w), int(h)
    except (IndexError, ValueError):
        sys.exit("[ERROR] Cannot read the video size of %s." % rec)


if __name__ == "__main__":
    main(sys.argv[1:])
