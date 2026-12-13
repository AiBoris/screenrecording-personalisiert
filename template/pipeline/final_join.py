"""Build the finished video: the preview cut with the avatar clips dropped in.

Usage:
    python pipeline/final_join.py <lead>          # real avatar clips -> out/<lead>/final.mp4
    python pipeline/final_join.py <lead> --stub   # test-pattern clips, no credits
                                                  # -> out/<lead>/stub/final-join/final-join-stub.mp4

Inputs: out/<lead>/preview/C-continuous-cut.mp4 (from preview_cut.py),
out/<lead>/voice/timeline.json, out/<lead>/voice/<intro|close>.mp3,
out/<lead>/avatar/<intro|close>.mp4 and out/<lead>/avatar/state.json.
Every part gets exactly its frame count; the cut's audio is copied unchanged.
"""

import hashlib
import json
import subprocess
import sys

import lead
from composite import (concat_copy, fill_filter, output_size, probe_duration,
                       require_tools, run, video_codec_args)
from preview_cut import PLACEHOLDER, count_frames

TOLERANCE = 14
MAX_MISSING_FRAMES = 3


def _fail(msg):
    sys.exit("[ERROR] " + msg)


def _sha1(path):
    digest = hashlib.sha1()
    with open(str(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _seek(frame, fps):
    """Seek position half a frame before the wanted frame (select by time)."""
    return max(0.0, (frame - 0.5) / float(fps))


def mean_color(cut, frame, fps):
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "%.5f" % _seek(frame, fps), "-i", str(cut),
         "-frames:v", "1", "-vf", "scale=1:1:flags=area", "-f", "rawvideo",
         "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    data = proc.stdout
    if len(data) < 3:
        _fail("Cannot read frame %d of %s." % (frame, cut))
    return data[0], data[1], data[2]


def is_placeholder(rgb):
    ref = (int(PLACEHOLDER[0:2], 16), int(PLACEHOLDER[2:4], 16), int(PLACEHOLDER[4:6], 16))
    return all(abs(a - b) <= TOLERANCE for a, b in zip(rgb, ref))


def load_timeline(base, sections, fps):
    tl_file = base / "voice" / "timeline.json"
    if not tl_file.is_file():
        _fail("%s not found. Run preview_cut.py %s first." % (tl_file, base.name))
    try:
        items = json.loads(tl_file.read_text(encoding="utf-8"))
    except ValueError as exc:
        _fail("%s is not valid JSON (%s). Re-run preview_cut.py." % (tl_file, exc))
    order = [it.get("section") for it in items] if isinstance(items, list) else None
    wanted = [s["id"] for s in sections]
    if order != wanted:
        _fail("Timeline order %s does not match the script %s. Re-run preview_cut.py."
              % (order, wanted))
    spans = []
    for it in items:
        f0 = int(round(float(it["start"]) * fps))
        n = int(round(float(it["length"]) * fps))
        spans.append([f0, n])
    for prev, cur in zip(spans, spans[1:]):
        if prev[0] + prev[1] != cur[0]:
            _fail("timeline.json has a gap or overlap at frame %d. Re-run preview_cut.py."
                  % cur[0])
    return tl_file, spans


def check_alignment(cut, sections, spans, total, fps):
    for sec, (f0, n) in zip(sections, spans):
        if sec["kind"] == "moment" or n < 1:
            continue
        inside = sorted({f0, f0 + n // 2, f0 + n - 1})
        outside = [f for f in (f0 - 1, f0 + n) if 0 <= f < total]
        for f in inside:
            if not is_placeholder(mean_color(cut, f, fps)):
                _fail("Frame %d of %s should be the placeholder but is not. The cut and the "
                      "timeline are out of sync; re-run preview_cut.py." % (f, sec["id"]))
        for f in outside:
            if is_placeholder(mean_color(cut, f, fps)):
                _fail("Frame %d next to %s is still the placeholder. The cut and the "
                      "timeline are out of sync; re-run preview_cut.py." % (f, sec["id"]))
    print("[OK] placeholders line up with the timeline")


def check_avatars(base, avatar_dir, sections):
    state_file = avatar_dir / "state.json"
    state = {}
    if state_file.is_file():
        try:
            state = json.loads(state_file.read_text(encoding="utf-8")).get("sections") or {}
        except (ValueError, AttributeError):
            _fail("%s is not valid JSON." % state_file)
    for sec in sections:
        if sec["kind"] == "moment":
            continue
        sid = sec["id"]
        clip = avatar_dir / ("%s.mp4" % sid)
        entry = state.get(sid) if isinstance(state, dict) else None
        if not clip.is_file() or not isinstance(entry, dict) or not entry.get("done"):
            _fail("Avatar clip for %s is missing (%s, state.json entry 'done'). Render the "
                  "avatar clips first - this uses HeyGen credits, so ask before rendering. "
                  "For a free test use --stub." % (sid, clip))
        voice = base / "voice" / ("%s.mp3" % sid)
        if not voice.is_file():
            _fail("%s not found. Re-run preview_cut.py." % voice)
        if entry.get("audio_sha1") != _sha1(voice):
            _fail("Avatar clip for %s was made from a different voice file than the current "
                  "voice/%s.mp3. It has to be rendered again (costs credits - ask first)."
                  % (sid, sid))
    print("[OK] avatar clips match the current voice")


def make_stub_clips(avatar_dir, sections, spans, w, h, fps):
    avatar_dir.mkdir(parents=True, exist_ok=True)
    for sec, (_, n) in zip(sections, spans):
        if sec["kind"] == "moment":
            continue
        dur = max(0.5, n / float(fps) - 0.4)
        run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
             "-i", "testsrc2=size=%dx%d:rate=%d:duration=%.3f" % (w, h, fps, dur),
             "-c:v", "libx264", "-pix_fmt", "yuv420p", avatar_dir / ("%s.mp4" % sec["id"])],
            "Creating stub clip for %s" % sec["id"])
    print("[OK] stub avatar clips in %s" % avatar_dir)


def build_moment_part(cut, f0, n, fps, target):
    run(["ffmpeg", "-y", "-v", "error", "-ss", "%.5f" % _seek(f0, fps), "-i", cut,
         "-vf", "setpts=N/(%d*TB),scale=in_range=tv:out_range=tv,format=yuv420p" % fps,
         "-frames:v", str(n), "-an", "-color_range", "tv"] + video_codec_args(fps) + [target],
        "Cutting frames %d-%d" % (f0, f0 + n - 1))


def build_avatar_part(clip, n, w, h, fps, target):
    vf = ("%s,fps=%d,tpad=stop_mode=clone:stop_duration=%.3f,setpts=N/(%d*TB),"
          "scale=out_range=tv,format=yuv420p" % (fill_filter(w, h), fps, n / float(fps) + 1.0, fps))
    run(["ffmpeg", "-y", "-v", "error", "-i", clip, "-vf", vf, "-frames:v", str(n), "-an",
         "-color_range", "tv"] + video_codec_args(fps) + [target],
        "Fitting avatar clip %s" % clip.name)
    return probe_duration(clip)


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}
    if len(args) != 1 or flags - {"--stub"}:
        sys.exit("Usage: python pipeline/final_join.py <lead> [--stub]")
    name, stub = args[0], "--stub" in flags

    require_tools()
    sections = lead.load_script(name)
    p = lead.paths(name)
    base = p["base"]
    w, h, fps = output_size()

    if stub:
        work = base / "stub" / "final-join"
        avatar_dir = work / "avatar"
        result = work / "final-join-stub.mp4"
    else:
        work = base / "final-join"
        avatar_dir = p["avatar"]
        result = base / "final.mp4"

    tl_file, spans = load_timeline(base, sections, fps)
    cut = base / "preview" / "C-continuous-cut.mp4"
    if not cut.is_file():
        _fail("%s not found. Run preview_cut.py %s first." % (cut, name))
    if cut.stat().st_mtime < tl_file.stat().st_mtime:
        _fail("The cut is older than voice/timeline.json. Re-run preview_cut.py %s." % name)

    expected = spans[-1][0] + spans[-1][1]
    got = count_frames(cut)
    if got != expected:
        missing = expected - got
        if 0 < missing <= MAX_MISSING_FRAMES and sections[-1]["kind"] == "close":
            spans[-1][1] -= missing
            print("! cut has %d frame(s) fewer than the timeline (audio slightly shorter); "
                  "close shortened to %d frames" % (missing, spans[-1][1]))
            expected = got
        else:
            _fail("The cut has %d frames, the timeline %d. Re-run preview_cut.py %s."
                  % (got, expected, name))

    if not stub:
        check_avatars(base, avatar_dir, sections)
    check_alignment(cut, sections, spans, expected, fps)
    if stub:
        make_stub_clips(avatar_dir, sections, spans, w, h, fps)

    parts_dir = work / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for i, (sec, (f0, n)) in enumerate(zip(sections, spans), 1):
        target = parts_dir / ("%02d-%s.mp4" % (i, sec["id"]))
        if sec["kind"] == "moment":
            build_moment_part(cut, f0, n, fps, target)
            note = ""
        else:
            clip_len = build_avatar_part(avatar_dir / ("%s.mp4" % sec["id"]), n, w, h, fps, target)
            diff = clip_len - n / float(fps)
            if diff < -0.5 / fps:
                note = "  (clip %.2fs short, last frame held)" % -diff
            elif diff > 0.5 / fps:
                note = "  (clip %.2fs longer, cut)" % diff
            else:
                note = ""
        have = count_frames(target)
        if have != n:
            _fail("Part %s has %d frames instead of %d. Check the input file." % (sec["id"], have, n))
        files.append(target)
        print("%-28s %5d frames  %6.2fs%s" % (lead.label(sec), n, n / float(fps), note))

    picture = work / "picture.mp4"
    concat_copy(files, picture, work / "parts.txt", "Joining the parts")
    run(["ffmpeg", "-y", "-v", "error", "-i", picture, "-i", cut,
         "-map", "0:v", "-map", "1:a", "-c", "copy", "-movflags", "+faststart", result],
        "Adding the voice track")
    final_frames = count_frames(result)
    if final_frames != expected:
        _fail("Result has %d frames, expected %d." % (final_frames, expected))
    print("[OK] %s %d frames (%.2fs)" % (result, final_frames, final_frames / float(fps)))


if __name__ == "__main__":
    main(sys.argv[1:])
