"""Stage 2: narration -> per-scene audio + word timings."""

from __future__ import annotations

from ..core.transcript import TAIL_GAP_S as GAP_S  # single source of truth
from ..media import duration_of
from ..providers import with_retry


def run(project, ctx) -> None:
    audio_dir = ctx.project_dir / "audio"
    audio_dir.mkdir(exist_ok=True)
    for scene in project.scenes:
        target = audio_dir / f"scene_{scene.id:02d}.mp3"
        path, words = with_retry(
            lambda t=scene.narration, o=target: ctx.tts.synth(t, o),
            label=f"TTS scene {scene.id}")
        scene.audio_path = path.relative_to(ctx.project_dir).as_posix()
        scene.words = words or []
        audio_dur = duration_of(ctx.ffprobe, path)
        scene.duration = round(audio_dur + GAP_S, 3)
        ctx.log(f"voice: scene {scene.id} -> {path.name} "
                f"({audio_dur:.1f}s, {len(scene.words)} word timings)")
