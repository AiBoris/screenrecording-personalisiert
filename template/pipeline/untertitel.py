"""
Subtitles for the finished video (optional). Free, local.

  .venv/bin/python pipeline/untertitel.py <lead>            out/<lead>/untertitel.vtt
  .venv/bin/python pipeline/untertitel.py <lead> --burn     also out/<lead>/final-untertitel.mp4
  .venv/bin/python pipeline/untertitel.py <lead> --stub     same for the free stub video

The times come from the word timings of every section (audio/<section>.json) and the section
starts in voice/timeline.json, so run it after preview_cut.py. The words are those of
script.json, so names are spelled as written, not as whisper heard them.
The .vtt file is uploaded next to the video (YouTube, Vimeo, video pages); final.mp4 stays
unchanged. --burn writes the text into a copy of the video.
"""
import json
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead  # noqa: E402
from composite import output_size, run  # noqa: E402
from preview_cut import LEAD_IN  # noqa: E402
from thumbnail import font  # noqa: E402

MAX_CHARS = 42      # per cue, one line
MIN_CUE = 0.8       # seconds a cue stays at least


def timed_words(sec, base):
    """[(word, start, end)] relative to the section start in the joined voice."""
    data = json.loads((base / "audio" / ("%s.json" % sec["id"])).read_text(encoding="utf-8"))
    heard = data.get("words") or []
    if not heard:
        lead._fail("%s has no word timings." % sec["id"])
    offset = max(0.0, float(heard[0]["start"]) - LEAD_IN)
    written = sec["text"].split()
    if len(written) == len(heard):
        return [(w, float(h["start"]) - offset, float(h["end"]) - offset)
                for w, h in zip(written, heard)]
    # counts differ (numbers, compounds): spread the written words over the spoken span
    t0 = float(heard[0]["start"]) - offset
    t1 = float(heard[-1]["end"]) - offset
    total = sum(len(w) for w in written) or 1
    out, t = [], t0
    for w in written:
        d = (t1 - t0) * len(w) / float(total)
        out.append((w, t, t + d))
        t += d
    return out


def _balanced(chunk):
    """Split one sentence into lines of about equal length, none over MAX_CHARS if possible."""
    text_len = len(" ".join(x[0] for x in chunk))
    n = -(-text_len // MAX_CHARS)
    if n <= 1:
        return [chunk]
    target = text_len / float(n)
    out, cur = [], []
    for item in chunk:
        cur.append(item)
        if len(out) < n - 1 and len(" ".join(x[0] for x in cur)) >= target:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def cues_for(words, start):
    sentences, cur = [], []
    for item in words:
        cur.append(item)
        if item[0][-1:] in ".?!:":
            sentences.append(cur)
            cur = []
    if cur:
        sentences.append(cur)
    cues = [c for sent in sentences for c in _balanced(sent)]
    return [(" ".join(x[0] for x in c), start + c[0][1], start + c[-1][2]) for c in cues]


def build_cues(name, base):
    sections = lead.load_script(name)
    tl = json.loads((base / "voice" / "timeline.json").read_text(encoding="utf-8"))
    starts = {t["section"]: (float(t["start"]), float(t["length"])) for t in tl}
    cues = []
    for sec in sections:
        if sec["id"] not in starts:
            lead._fail("%s is not in voice/timeline.json. Run preview_cut.py first." % sec["id"])
        s, length = starts[sec["id"]]
        for text, a, b in cues_for(timed_words(sec, base), s):
            cues.append([text, a, min(b, s + length)])
    for i, c in enumerate(cues):          # stay readable, never overlap the next cue
        nxt = cues[i + 1][1] if i + 1 < len(cues) else c[2] + MIN_CUE
        c[2] = min(max(c[2], c[1] + MIN_CUE), nxt)
    return cues


def ts(t):
    ms = int(round(t * 1000))
    return "%02d:%02d:%02d.%03d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def cue_image(text, w, h, path):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f = font(int(h * 0.042))
    box = d.textbbox((0, 0), text, font=f)
    tw, th = box[2] - box[0], box[3] - box[1]
    pad = int(h * 0.016)
    y = int(h * 0.88) - th
    x = (w - tw) // 2
    d.rounded_rectangle([x - pad * 2, y - pad, x + tw + pad * 2, y + th + pad * 1.6],
                        radius=pad, fill=(0, 0, 0, 200))
    d.text((x - box[0], y - box[1] + pad // 3), text, font=f, fill=(255, 255, 255, 255))
    img.save(path)


def burn(video, cues, target):
    w, h, fps = output_size()
    with tempfile.TemporaryDirectory() as tmp:
        inputs, chain, last = ["-i", str(video)], [], "0:v"
        for i, (text, a, b) in enumerate(cues):
            png = Path(tmp) / ("c%03d.png" % i)
            cue_image(text, w, h, png)
            inputs += ["-i", str(png)]
            out = "v%d" % i
            chain.append("[%s][%d:v]overlay=0:0:enable='between(t,%.3f,%.3f)'[%s]"
                         % (last, i + 1, a, b, out))
            last = out
        script = Path(tmp) / "filter.txt"
        script.write_text(";".join(chain), encoding="utf-8")
        run(["ffmpeg", "-y", "-v", "error"] + inputs +
            ["-filter_complex_script", str(script), "-map", "[%s]" % last, "-map", "0:a?",
             "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
             "-c:a", "copy", str(target)], "Burning in the subtitles")


def main(argv):
    names = [a for a in argv if not a.startswith("--")]
    if len(names) != 1:
        sys.exit("Usage: python pipeline/untertitel.py <lead> [--burn] [--stub]")
    name, stub = names[0], "--stub" in argv
    p = lead.paths(name)
    base = p["base"]
    cues = build_cues(name, base)
    out_dir = base / "stub" if stub else base
    out_dir.mkdir(parents=True, exist_ok=True)
    vtt = out_dir / "untertitel.vtt"
    lines = ["WEBVTT", ""]
    for i, (text, a, b) in enumerate(cues, 1):
        lines += [str(i), "%s --> %s" % (ts(a), ts(b)), text, ""]
    vtt.write_text("\n".join(lines), encoding="utf-8")
    print("[OK] %s  %d cues" % (vtt, len(cues)))
    if "--burn" in argv:
        video = (base / "stub" / "final-join" / "final-join-stub.mp4") if stub else p["final"]
        if not video.is_file():
            lead._fail("%s not found. Join the video first (final_join.py)." % video)
        target = out_dir / "final-untertitel.mp4"
        burn(video, cues, target)
        print("[OK] %s" % target)


if __name__ == "__main__":
    main(sys.argv[1:])
