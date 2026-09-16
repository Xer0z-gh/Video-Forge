"""Proactive suggestion engine — deterministic analysis of the document
that produces previewable changesets, no model required.

This is the "proactive but never intrusive" half of the copilot: it
computes op-bundles and offers them; declining costs nothing, applying is
atomic, reverting is one undo. Every detector reuses the same edit
builders the human and the intent compiler use."""

from __future__ import annotations

from ..core.edits import ripple_delete
from ..core.model import Document
from ..core.timebase import s_to_ticks, ticks_to_s
from ..core.transcript import (build_transcript, filler_words, remove_fillers,
                               silence_spans, tighten_silences)
from .changeset import Changeset, build_changeset

LEAD_DEAD_AIR_S = 1.2
TRAIL_DEAD_AIR_S = 1.2
KEEP_PAD_S = 0.3


def analyze(doc: Document, seq_id: str) -> list[Changeset]:
    """Return ranked changesets the editor may want. Ordered by estimated
    time saved (biggest cleanup first)."""
    if seq_id not in doc.sequences:
        return []
    words = build_transcript(doc, seq_id)
    out: list[Changeset] = []

    n_fillers = len(filler_words(words))
    if n_fillers:
        op, _ = remove_fillers(doc, seq_id)
        if op is not None:
            out.append(build_changeset(
                doc, seq_id, op, "suggestion",
                f"Remove {n_fillers} filler word(s)",
                source={"detector": "fillers", "count": n_fillers}))

    sil = silence_spans(words, min_gap_s=0.6, keep_s=0.25)
    if sil:
        op, n = tighten_silences(doc, seq_id)
        if op is not None:
            out.append(build_changeset(
                doc, seq_id, op, "suggestion",
                f"Tighten {n} long pause(s)",
                source={"detector": "silences", "count": n}))

    seq = doc.sequences[seq_id]
    dur = seq.duration()
    if words:
        lead = ticks_to_s(words[0].start)
        if lead > LEAD_DEAD_AIR_S:
            cut_to = words[0].start - s_to_ticks(KEEP_PAD_S)
            op = ripple_delete(doc, seq_id, 0, cut_to)
            out.append(build_changeset(
                doc, seq_id, op, "suggestion",
                f"Trim {ticks_to_s(cut_to):.1f}s of dead air before the first word",
                source={"detector": "lead_dead_air"}))
        trail = ticks_to_s(dur - words[-1].end)
        if trail > TRAIL_DEAD_AIR_S:
            t0 = words[-1].end + s_to_ticks(KEEP_PAD_S)
            if t0 < dur:
                op = ripple_delete(doc, seq_id, t0, dur)
                out.append(build_changeset(
                    doc, seq_id, op, "suggestion",
                    f"Trim {ticks_to_s(dur - t0):.1f}s of trailing dead air",
                    source={"detector": "trail_dead_air"}))

    out.sort(key=lambda c: c.preview["before"]["duration_s"]
             - c.preview["after"]["duration_s"], reverse=True)
    return out
