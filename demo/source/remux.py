#!/usr/bin/env python3
"""Sync a new recording to the English voice track and captions already in demo/."""
import bisect
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

src = Path(__file__).resolve().parent
work = Path(os.environ.get("FOLDBACK_DEMO_WORK") or Path(tempfile.gettempdir()) / "foldback-demo-work")
out = Path(os.environ.get("FOLDBACK_DEMO_OUT") or src / "out")
out.mkdir(parents=True, exist_ok=True)
original = src.parent / "foldback-demo.mp4"
video = out / "foldback-demo.mp4"
if original.resolve() == video.resolve():
    raise ValueError("Choose a separate output directory to keep the input video available.")
recording = json.loads((work / "frames.json").read_text(encoding="utf-8"))
timeline = json.loads((work / "timeline.json").read_text(encoding="utf-8"))
duration = float(subprocess.check_output([
    "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration",
    "-of", "csv=p=0", original
]))
# Map each scene separately so a slow click cannot shift later scenes.
times = [0] + [s["start"] for s in timeline["segments"]] + [timeline["total"]]
targets = [0] + [s["at"] for s in timeline["segments"]] + [duration]


def sync(t):
    if t <= 0:
        return 0
    i = bisect.bisect_right(times, t)
    if i == len(times):
        return duration
    fraction = (t - times[i-1]) / (times[i] - times[i-1])
    return targets[i-1] + fraction * (targets[i] - targets[i-1])


# Select one still per changed 30 fps frame. Keeping long pauses as durations avoids
# thousands of image decodes while preserving the motion of the pointer.
frames = {}
for item in recording["frames"]:
    frame = round(sync(item["t"]) * 30)
    if frame < round(duration * 30):
        frames[frame] = Path(item["f"]).resolve().as_posix()
if min(frames) > 0:
    frames[0] = frames[min(frames)]
if max(frames) < targets[-2] * 30:
    raise ValueError("Missing end card. Check capture timestamps.")
ticks = sorted(frames)
manifest = work / "sync.ffconcat"
with manifest.open("w", encoding="utf-8", newline="\n") as f:
    f.write("ffconcat version 1.0\n")
    for a, b in zip(ticks, ticks[1:] + [round(duration * 30)]):
        name = frames[a].replace("'", "'\\''")
        f.write(f"file '{name}'\noption framerate 30\nduration {(b-a)/30:.7f}\n")
    f.write(f"file '{name}'\noption framerate 30\n")
print(len(ticks), "distinct frames across", len(times)-2, "scenes", flush=True)
subprocess.run([
    "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", manifest,
    "-i", original, "-map", "0:v:0", "-map", "1:a:0", "-t", str(duration),
    "-vf", "scale=in_range=full:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709,format=yuv420p,fps=30",
    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
    "-c:v", "libx264", "-crf", "22", "-preset", "medium", "-tune", "stillimage", "-profile:v", "high",
    "-level", "4.1", "-g", "120", "-c:a", "copy", "-movflags", "+faststart", video
], check=True)
shutil.copyfile(src.parent / "foldback-demo.vtt", out / "foldback-demo.vtt")
shutil.copyfile(frames[0], out / "poster.jpg")
print(video, video.stat().st_size, "bytes")
