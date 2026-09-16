"""Stage 6: assembly via the kernel renderer.

S3 render unification: one renderer, two front doors. The pipeline gets
everything the kernel export path has — two-pass loudnorm mastering,
NVENC with libx264 fallback, and configured scene crossfades — from the
same code `forge export` runs."""

from __future__ import annotations

from ..export import LOUDNORM_VIDEO, render_cuts
from ..media import MediaError
from .captions import kernel_doc_for


def run(project, ctx) -> None:
    out_dir = ctx.project_dir / "out"
    out_dir.mkdir(exist_ok=True)
    doc = kernel_doc_for(project, ctx.config)

    captions = None
    if ctx.config.get("burn_captions", True):
        captions = "captions.ass"
        if not (out_dir / captions).exists():
            raise MediaError("out/captions.ass missing — run the captions "
                             "stage before assemble")

    stats = render_cuts(doc, out_dir / "final.mp4",
                        base_dir=ctx.project_dir, captions=captions,
                        loudnorm=LOUDNORM_VIDEO,
                        ffmpeg=ctx.ffmpeg, ffprobe=ctx.ffprobe, log=ctx.log)
    ctx.log(f"assemble: out/final.mp4 ({stats['duration_s']:.1f}s, "
            f"{stats['segments']} segment(s), "
            f"{stats['transitions']} crossfade(s), {stats['encoder']}, "
            "kernel renderer)")
