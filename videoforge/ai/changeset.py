"""Changeset — a proposed edit, previewable before it touches the document.

A changeset wraps a CompositeOp plus a computed preview (what applying it
would do to the timeline). This is the "pull request for your timeline"
object: show it, apply it as one journaled op, or discard it — the human
(or the shell) decides."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.model import Document, new_id
from ..core.ops import CompositeOp
from ..core.timebase import ticks_to_s
from ..core.transcript import build_transcript


def summarize(doc: Document, seq_id: str) -> dict:
    seq = doc.sequences[seq_id]
    return {"duration_s": round(ticks_to_s(seq.duration()), 3),
            "words": len(build_transcript(doc, seq_id)),
            "clips": sum(len(t.clips) for t in seq.tracks)}


@dataclass
class Changeset:
    id: str
    kind: str          # "suggestion" | "intent"
    title: str
    op: CompositeOp
    preview: dict
    source: dict = field(default_factory=dict)  # detector name or intent call

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title,
                "preview": self.preview, "source": self.source,
                "op_count": len(self.op) if isinstance(self.op, CompositeOp) else 1}


def _effects(before: dict, after: dict) -> list[str]:
    out = []
    dd = round(before["duration_s"] - after["duration_s"], 2)
    if abs(dd) >= 0.01:
        verb = "shortens" if dd > 0 else "lengthens"
        out.append(f"{verb} timeline by {abs(dd):.2f}s "
                   f"({before['duration_s']:.2f}s → {after['duration_s']:.2f}s)")
    dw = before["words"] - after["words"]
    if dw:
        out.append(f"removes {dw} word(s)")
    dc = after["clips"] - before["clips"]
    if dc:
        out.append(f"{'adds' if dc > 0 else 'removes'} {abs(dc)} clip segment(s)")
    return out or ["no change"]


def build_changeset(doc: Document, seq_id: str, op: CompositeOp, kind: str,
                    title: str, source: dict | None = None) -> Changeset:
    """Compute a changeset's preview by applying its op to a throwaway copy
    of the document — the real document is never touched here."""
    before = summarize(doc, seq_id)
    work = doc.copy()
    op.apply(work)
    after = summarize(work, seq_id)
    preview = {"before": before, "after": after, "effects": _effects(before, after)}
    return Changeset(id=new_id(), kind=kind, title=title, op=op,
                     preview=preview, source=source or {})
