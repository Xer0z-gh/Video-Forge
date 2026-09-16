"""Stage 4: scene card + narration -> per-scene video clip (Ken Burns, fades).

After rendering, each scene's duration is re-measured from the actual clip so
downstream caption/chapter offsets absorb encoder frame rounding.
"""

from __future__ import annotations

import math

from ..media import duration_of, run_ffmpeg

FPS = 30
FADE_S = 0.3


def _kenburns(index: int, frames: int) -> str:
    # pre-upscale kills zoompan's subpixel jitter; alternate push-in/pull-out
    if index % 2 == 1:
        z = "min(1+0.00045*on,1.13)"
    else:
        z = "max(1.13-0.00045*on,1.0)"
    return ("scale=3840:2160,"
            f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s=1920x1080:fps={FPS}")


def run(project, ctx) -> None:
    clip_dir = ctx.project_dir / "clips"
    clip_dir.mkdir(exist_ok=True)
    total = len(project.scenes)
    for scene in project.scenes:
        dur = float(scene.duration or 3.0)
        frames = int(math.ceil(dur * FPS)) + 2
        vf = (_kenburns(scene.id, frames)
              + f",fade=t=in:st=0:d={FADE_S}"
              + f",fade=t=out:st={max(dur - FADE_S, 0):.3f}:d={FADE_S}"
              + ",format=yuv420p")
        out = clip_dir / f"scene_{scene.id:02d}.mp4"
        run_ffmpeg(ctx.ffmpeg, [
            # single-frame image input (no -loop): zoompan generates all
            # frames from frame one, so the zoom never resets mid-scene
            "-i", str(ctx.project_dir / scene.image_path),
            "-i", str(ctx.project_dir / scene.audio_path),
            "-filter_complex", f"[0:v]{vf}[v];[1:a]aresample=44100,apad[a]",
            "-map", "[v]", "-map", "[a]",
            "-t", f"{dur:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-ar", "44100",
            str(out),
        ])
        scene.video_path = out.relative_to(ctx.project_dir).as_posix()
        scene.duration = round(duration_of(ctx.ffprobe, out), 3)
        ctx.log(f"scenes: clip {scene.id}/{total} rendered ({scene.duration:.2f}s)")
