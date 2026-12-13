"""Cut the screen recording onto the voice track (preview with avatar placeholders).

Usage:
    python pipeline/preview_cut.py <lead> [output.mp4]

Default output: out/<lead>/preview/C-continuous-cut.mp4

Inputs: out/<lead>/script.json, out/<lead>/audio/<id>.mp3 + <id>.json (word
timestamps) and out/<lead>/edit.json (pieces of the recording per moment).
intro/close become a flat #1F3D2B placeholder. Section borders sit on whole
frames. Also writes the per-section voice clips for the avatar renders to
out/<lead>/voice/<id>.mp3 and out/<lead>/voice/timeline.json.
"""

import json
import re
import sys
from pathlib import Path

import lead
from composite import (concat_copy, fit_filter, output_size, probe_duration,
                       require_tools, run, video_codec_args)

PLACEHOLDER = "1F3D2B"
RATE = 48000
LEAD_IN = 0.05        # seconds kept before the first word
LAST_TAIL = 0.5       # seconds kept after the last word of the last section
SECTION_LUFS = -18.0
TARGET_LUFS = -16.0


def _fail(msg):
    sys.exit("[ERROR] " + msg)


def _load_json(path, hint):
    if not path.is_file():
        _fail("%s not found. %s" % (path, hint))
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        _fail("%s is not valid JSON (%s)." % (path, exc))


def _loudnorm_stats(cmd_inputs, filt, what):
    """Run a loudnorm measuring pass and return its JSON statistics."""
    proc = run(["ffmpeg", "-hide_banner", "-nostats"] + cmd_inputs +
               ["-af", filt, "-f", "null", "-"], what)
    text = proc.stderr.decode("utf-8", "replace")
    blocks = re.findall(r"\{[^{}]*\}", text)
    if not blocks:
        _fail("%s: no loudness statistics in the ffmpeg output." % what)
    return json.loads(blocks[-1])


def _as_float(value, default):
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    return f if f == f and abs(f) != float("inf") else default


# ---------------------------------------------------------------- voice

def word_window(sec_id, words_file, gap, is_last):
    data = _load_json(words_file, "Create word timestamps for %s first." % sec_id)
    items = data.get("words") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        _fail("%s has no words. Re-create the word timestamps." % words_file)
    try:
        first = float(items[0]["start"])
        last = float(items[-1]["end"])
    except (KeyError, TypeError, ValueError):
        _fail("%s: every word needs numeric 'start' and 'end'." % words_file)
    start = max(0.0, first - LEAD_IN)
    end = last + (LAST_TAIL if is_last else gap)
    if end <= start:
        _fail("%s: word times are inconsistent (end before start)." % words_file)
    return start, end


def build_voice(sections, base, work, gap):
    """Trim, level and join the section voices. Returns (wav path, samples per section)."""
    seg_files, sample_counts = [], []
    for i, sec in enumerate(sections):
        mp3 = base / "audio" / ("%s.mp3" % sec["id"])
        if not mp3.is_file():
            _fail("%s not found. Create the voice for %s first." % (mp3, sec["id"]))
        start, end = word_window(sec["id"], base / "audio" / ("%s.json" % sec["id"]),
                                 gap, i == len(sections) - 1)
        s0 = int(round(start * RATE))
        s1 = int(round(end * RATE))
        trim = ("aresample=%d,aformat=channel_layouts=stereo,apad,"
                "atrim=start_sample=%d:end_sample=%d,asetpts=PTS-STARTPTS" % (RATE, s0, s1))
        stats = _loudnorm_stats(["-i", str(mp3)], trim + ",loudnorm=print_format=json",
                                "Measuring loudness of %s" % sec["id"])
        measured = _as_float(stats.get("input_i"), None)
        gain = 0.0 if measured is None else SECTION_LUFS - measured
        print("voice %-8s %6.2fs  %s LUFS -> gain %+.1f dB"
              % (sec["id"], (s1 - s0) / float(RATE),
                 "silent" if measured is None else "%.1f" % measured, gain))
        seg = work / ("voice-%02d-%s.wav" % (i + 1, sec["id"]))
        run(["ffmpeg", "-y", "-v", "error", "-i", mp3,
             "-af", trim + ",volume=%.3fdB" % gain,
             "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_f32le", seg],
            "Levelling voice %s" % sec["id"])
        seg_files.append(seg)
        sample_counts.append(s1 - s0)

    total = sum(sample_counts)
    joined = work / "voice-joined.wav"
    inputs = []
    for f in seg_files:
        inputs += ["-i", str(f)]
    chain = "".join("[%d:a]" % i for i in range(len(seg_files)))
    chain += "concat=n=%d:v=0:a=1,alimiter=limit=0.89:level=false:latency=1[a]" % len(seg_files)
    run(["ffmpeg", "-y", "-v", "error"] + inputs +
        ["-filter_complex", chain, "-map", "[a]", "-ar", str(RATE), "-c:a", "pcm_f32le", joined],
        "Joining the voice sections")

    stats = _loudnorm_stats(["-i", str(joined)],
                            "loudnorm=I=%.1f:TP=-1.5:LRA=11:print_format=json" % TARGET_LUFS,
                            "Measuring the joined voice")
    norm = ("loudnorm=I=%.1f:TP=-1.5:LRA=11:measured_I=%s:measured_TP=%s:measured_LRA=%s:"
            "measured_thresh=%s:offset=%s:linear=true"
            % (TARGET_LUFS,
               _as_float(stats.get("input_i"), -70.0), _as_float(stats.get("input_tp"), -70.0),
               _as_float(stats.get("input_lra"), 0.0),
               _as_float(stats.get("input_thresh"), -80.0),
               _as_float(stats.get("target_offset"), 0.0)))
    voice = work / "voice.wav"
    # loudnorm works at 192 kHz internally: resample back and pin the exact length
    run(["ffmpeg", "-y", "-v", "error", "-i", joined,
         "-af", norm + ",aresample=%d,apad,atrim=end_sample=%d" % (RATE, total),
         "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_s16le", voice],
        "Normalising the voice track")
    return voice, sample_counts


# ---------------------------------------------------------------- picture

def frame_bounds(sample_counts, fps):
    """Cumulative section ends rounded to whole frames -> list of (first, count)."""
    bounds, acc, prev = [], 0, 0
    for n in sample_counts:
        acc += n
        end_frame = int(round(acc * fps / float(RATE)))
        bounds.append((prev, end_frame - prev))
        prev = end_frame
    return bounds


def parse_pieces(sec_id, raw):
    if not isinstance(raw, list) or not raw:
        _fail("edit.json has no pieces for %s. Add e.g. \"%s\": [[start, end]]." % (sec_id, sec_id))
    pieces = []
    for k, item in enumerate(raw, 1):
        if isinstance(item, dict) and "freeze" in item:
            try:
                t, d = float(item["freeze"]), float(item.get("dur", 0))
            except (TypeError, ValueError):
                _fail("edit.json %s piece %d: freeze and dur must be numbers." % (sec_id, k))
            if d <= 0 or t < 0:
                _fail("edit.json %s piece %d: freeze needs t >= 0 and dur > 0." % (sec_id, k))
            pieces.append(("freeze", t, d))
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            try:
                a, b = float(item[0]), float(item[1])
            except (TypeError, ValueError):
                _fail("edit.json %s piece %d: [start, end] must be numbers." % (sec_id, k))
            if b <= a or a < 0:
                _fail("edit.json %s piece %d: end must be after start." % (sec_id, k))
            pieces.append(("range", a, b - a))
        else:
            _fail("edit.json %s piece %d: use [start, end] or {\"freeze\": t, \"dur\": d}."
                  % (sec_id, k))
    return pieces


def render_placeholder(n, w, h, fps, target):
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "color=c=0x%s:s=%dx%d:r=%d" % (PLACEHOLDER, w, h, fps),
         "-frames:v", str(n)] + video_codec_args(fps) + ["-an", target],
        "Rendering placeholder")


def render_range(rec, start, length, n, w, h, fps, target):
    vf = ("fps=%d,%s,tpad=stop_mode=clone:stop_duration=%.3f,setpts=N/(%d*TB),format=yuv420p"
          % (fps, fit_filter(w, h), n / float(fps) + 1.0, fps))
    run(["ffmpeg", "-y", "-v", "error", "-ss", "%.4f" % start, "-t", "%.4f" % length,
         "-i", rec, "-vf", vf, "-frames:v", str(n), "-an"] + video_codec_args(fps) + [target],
        "Cutting %.2f-%.2fs" % (start, start + length))


def render_freeze(rec, t, n, w, h, fps, target, still):
    run(["ffmpeg", "-y", "-v", "error", "-ss", "%.4f" % t, "-i", rec, "-frames:v", "1",
         "-vf", fit_filter(w, h), still], "Grabbing still at %.2fs" % t)
    run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(fps), "-i", still,
         "-vf", "setpts=N/(%d*TB),format=yuv420p" % fps,
         "-frames:v", str(n), "-an"] + video_codec_args(fps) + [target],
        "Rendering still at %.2fs" % t)


def count_frames(path):
    proc = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
                "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", path],
               "Counting frames of %s" % Path(str(path)).name)
    try:
        return int(proc.stdout.decode().strip().split(",")[0])
    except ValueError:
        _fail("Cannot count the frames of %s." % path)


def build_picture(sections, bounds, edit, rec, rec_len, w, h, fps, work):
    files = []
    for sec, (f0, n) in zip(sections, bounds):
        voice_len = n / float(fps)
        if n < 1:
            _fail("Section %s is shorter than one frame. Check its words." % sec["id"])
        if sec["kind"] != "moment":
            target = work / ("pic-%s.mp4" % sec["id"])
            render_placeholder(n, w, h, fps, target)
            files.append(target)
            print("%-8s voice %6.2fs  placeholder %d frames" % (sec["id"], voice_len, n))
            continue

        src = sec["moment"].get("source") or rec
        src_len = sec["moment"]["length"] if sec["moment"].get("source") else rec_len
        raw = edit.get(sec["id"])
        if raw is None and sec["moment"].get("source"):
            raw = [[0.0, sec["moment"]["length"]]]
        pieces = parse_pieces(sec["id"], raw)
        counts = [int(round(d * fps)) for _, _, d in pieces]
        rest = n - sum(counts[:-1])
        if rest < 1:
            _fail("Pieces for %s (%.2fs) are longer than its voice (%.2fs). Shorten them "
                  "in edit.json." % (sec["id"], sum(d for _, _, d in pieces), voice_len))
        delta = rest - counts[-1]
        counts[-1] = rest
        for k, (kind, t, d) in enumerate(pieces):
            if t + (0 if kind == "freeze" else d) > src_len + 0.05:
                _fail("edit.json %s piece %d reaches past the end of its source (%.2fs)."
                      % (sec["id"], k + 1, src_len))
            target = work / ("pic-%s-%02d.mp4" % (sec["id"], k + 1))
            if kind == "range":
                render_range(src, t, d, counts[k], w, h, fps, target)
            else:
                render_freeze(src, t, counts[k], w, h, fps, target,
                              work / ("still-%s-%02d.png" % (sec["id"], k + 1)))
            files.append(target)
        pieces_len = sum(d for _, _, d in pieces)
        if delta > 0:
            how = "last piece held +%.2fs" % (delta / float(fps))
        elif delta < 0:
            how = "last piece cut -%.2fs" % (-delta / float(fps))
        else:
            how = "exact"
        print("%-8s voice %6.2fs  pieces %6.2fs  %s" % (sec["id"], voice_len, pieces_len, how))
    return files


# ---------------------------------------------------------------- main

def main(argv):
    if len(argv) not in (1, 2) or any(a.startswith("--") for a in argv):
        sys.exit("Usage: python pipeline/preview_cut.py <lead> [output.mp4]")
    name = argv[0]
    require_tools()
    sections = lead.load_script(name)
    p = lead.paths(name)
    base = p["base"]
    target = Path(argv[1]).resolve() if len(argv) == 2 else base / "preview" / "C-continuous-cut.mp4"
    work = base / "preview" / "work"
    work.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    w, h, fps = output_size()

    edit = _load_json(base / "edit.json", "Write edit.json with the pieces per moment.")
    gap = _as_float(edit.get("gap", 0.3), 0.3)
    edit_sections = edit.get("sections") if isinstance(edit.get("sections"), dict) else {}
    for sec in sections:
        if (sec["kind"] == "moment" and sec["id"] not in edit_sections
                and not sec["moment"].get("source")):
            _fail("edit.json has no entry for %s. Add its pieces under 'sections'." % sec["id"])

    rec = lead.recording_path()
    rec_len = probe_duration(rec)

    voice, sample_counts = build_voice(sections, base, work, gap)
    bounds = frame_bounds(sample_counts, fps)
    total_frames = bounds[-1][0] + bounds[-1][1]

    files = build_picture(sections, bounds, edit_sections, rec, rec_len, w, h, fps, work)
    picture = work / "picture.mp4"
    concat_copy(files, picture, work / "picture.txt", "Joining the picture")
    got = count_frames(picture)
    if got != total_frames:
        _fail("Picture has %d frames, expected %d. Re-run; if it persists, check the recording."
              % (got, total_frames))

    # voice clips for the avatar renders, cut on exactly the same frame borders
    voice_dir = base / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)
    timeline = []
    for sec, (f0, n) in zip(sections, bounds):
        s0 = int(round(f0 * RATE / float(fps)))
        s1 = int(round((f0 + n) * RATE / float(fps)))
        run(["ffmpeg", "-y", "-v", "error", "-i", voice,
             "-af", "apad,atrim=start_sample=%d:end_sample=%d,asetpts=PTS-STARTPTS,aresample=44100"
             % (s0, s1),
             "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "128k",
             voice_dir / ("%s.mp3" % sec["id"])],
            "Writing voice clip %s" % sec["id"])
        timeline.append({"section": sec["id"], "start": round(f0 / float(fps), 4),
                         "length": round(n / float(fps), 4)})
    (voice_dir / "timeline.json").write_text(json.dumps(timeline, indent=2) + "\n",
                                             encoding="utf-8")

    run(["ffmpeg", "-y", "-v", "error", "-i", picture, "-i", voice,
         "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
         "-ar", str(RATE), "-movflags", "+faststart", target],
        "Muxing picture and voice")
    print("[OK] %s %.2fs" % (target, probe_duration(target)))


if __name__ == "__main__":
    main(sys.argv[1:])
