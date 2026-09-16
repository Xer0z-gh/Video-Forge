"""Stage 5: caption sidecars via the kernel caption kit.

S3 render unification: the pipeline is now a front door onto the same
document/caption/render path `forge` uses — one implementation of caption
grouping and timing. When `scene_transition` is configured, sidecar
timing is pre-compensated for the crossfade overlap so SRT/ASS match the
final render exactly."""

from __future__ import annotations

from ..core import captions as kcap
from ..core.edits import set_transitions
from ..core.importer import from_pipeline_project
from ..core.transcript import build_transcript
from ..export import plan_transitions, shift_ticks


def kernel_doc_for(project, config):
    """Pipeline project -> kernel document, with configured scene
    crossfades applied (shared by the captions and assemble stages)."""
    doc = from_pipeline_project(project)
    st = config.get("scene_transition")
    if st:
        op = set_transitions(doc, doc.root_sequence_id,
                             kind=st.get("kind", "fade"),
                             duration_s=float(st.get("duration_s", 0.4)))
        if op is not None:
            op.apply(doc)
    return doc


def run(project, ctx) -> None:
    out_dir = ctx.project_dir / "out"
    out_dir.mkdir(exist_ok=True)
    doc = kernel_doc_for(project, ctx.config)
    seq_id = doc.root_sequence_id
    words = build_transcript(doc, seq_id)
    transitions = plan_transitions(doc, seq_id)
    if transitions:
        words = [type(w)(w.text, shift_ticks(w.start, transitions),
                         shift_ticks(w.end, transitions), w.clip_id, w.track_id)
                 for w in words]
    groups = kcap.group_transcript(words)
    (out_dir / "captions.srt").write_text(kcap.srt(groups), encoding="utf-8")
    (out_dir / "captions.ass").write_text(kcap.ass_static(groups, portrait=False),
                                          encoding="utf-8")
    note = f", {len(transitions)} crossfade(s) compensated" if transitions else ""
    ctx.log(f"captions: {len(groups)} lines -> out/captions.srt, "
            f"out/captions.ass (kernel path{note})")
