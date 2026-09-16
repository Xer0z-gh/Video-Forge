"""Stage 7: thumbnail, upload metadata (title/description/tags/chapters), and
an honest quality report. Fully offline — SEO copy was generated in stage 1."""

from __future__ import annotations

import json

from ..media import probe
from . import visuals


def _fmt_ts(t: float) -> str:
    m, s = divmod(int(t), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def chapters_for(project) -> list[dict]:
    chapters, offset = [], 0.0
    for scene in project.scenes:
        chapters.append({"time": _fmt_ts(offset), "title": scene.title})
        offset += scene.duration or 0
    return chapters


def run(project, ctx) -> None:
    out_dir = ctx.project_dir / "out"
    out_dir.mkdir(exist_ok=True)
    meta = project.script_meta

    palette = visuals.pick_palette(project.brief.topic)
    thumb = out_dir / "thumbnail.png"
    visuals.render_thumbnail(
        meta.thumbnail_text or (meta.title_options[0] if meta.title_options
                                else project.brief.topic),
        palette, thumb)

    chapters = chapters_for(project)
    desc_lines = [meta.description.strip(), ""]
    if len(chapters) >= 3:  # YouTube requires >=3 chapters starting at 0:00
        desc_lines += ["Chapters:"] + [f"{c['time']} {c['title']}" for c in chapters]
    (out_dir / "description.txt").write_text(
        "\n".join(desc_lines).strip() + "\n", encoding="utf-8")

    final = out_dir / "final.mp4"
    info = probe(ctx.ffprobe, final)
    dur = float(info["format"]["duration"])
    size_mb = final.stat().st_size / 1e6
    words = sum(len(s.narration.split()) for s in project.scenes)
    wpm = words / (dur / 60) if dur else 0.0

    target_s = project.brief.target_minutes * 60
    checks = [
        ("duration vs target", f"{dur:.0f}s vs {target_s:.0f}s",
         abs(dur - target_s) <= max(20, target_s * 0.25)),
        ("speaking pace", f"{wpm:.0f} wpm", 110 <= wpm <= 185),
        ("chapters", f"{len(chapters)}", len(chapters) >= 3),
        ("captions sidecar", "captions.srt", (out_dir / "captions.srt").exists()),
        ("thumbnail", "thumbnail.png", thumb.exists()),
    ]

    metadata = {
        "title": meta.title_options[0] if meta.title_options else project.brief.topic,
        "title_options": meta.title_options,
        "tags": meta.tags,
        "chapters": chapters,
        "duration_s": round(dur, 2),
        "file_size_mb": round(size_mb, 1),
        "words": words,
        "wpm": round(wpm, 1),
        "checks": [{"name": n, "value": v, "ok": ok} for n, v, ok in checks],
    }
    (out_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8")

    ctx.log("package: upload-ready artifacts in out/ "
            "(final.mp4, thumbnail.png, description.txt, metadata.json, captions.srt)")
    for n, v, ok in checks:
        ctx.log(f"  [{'ok' if ok else 'WARN'}] {n}: {v}")
