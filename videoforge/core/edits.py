"""Edit builders: compose primitive ops into atomic CompositeOps (ripple
delete, timeline insertion, ...). Builders simulate against a copy of the
document while composing, so the resulting bundle is valid by construction
when dispatched against the real document."""

from __future__ import annotations

from .model import Clip, Document, new_id
from .ops import (CompositeOp, InsertClip, MoveClip, Op, OpError, RemoveClip,
                  SetClipProperty, SplitClip, TrimClip)


class _Builder:
    def __init__(self, doc: Document):
        self.sim = doc.copy()
        self.ops: list[Op] = []

    def do(self, op: Op):
        op.apply(self.sim)  # raises OpError if the composition went wrong
        self.ops.append(op)

    def composite(self) -> CompositeOp:
        return CompositeOp.build(self.ops)


def insert_clip(doc: Document, sequence_id: str, track_id: str, source: dict,
                start: int, duration: int, **clip_fields) -> tuple[InsertClip, str]:
    """Build an InsertClip op with a freshly assigned id (ids are chosen at
    build time — never inside apply — so journal replay is deterministic)."""
    clip = Clip(id=new_id(), source=source, start=start, duration=duration,
                **clip_fields)
    op = InsertClip(sequence_id=sequence_id, track_id=track_id,
                    clip=clip.to_dict())
    return op, clip.id


def ripple_delete(doc: Document, sequence_id: str, t0: int, t1: int,
                  track_ids: list[str] | None = None) -> CompositeOp:
    """Delete [t0, t1) from the timeline and close the gap: clips inside the
    range are removed, clips spanning an edge are split/trimmed, and
    everything after t1 shifts left by (t1 - t0)."""
    if not (0 <= t0 < t1):
        raise OpError(f"invalid ripple range [{t0}, {t1})")
    shift = t1 - t0
    b = _Builder(doc)
    seq = b.sim.sequence(sequence_id)
    targets = [t for t in seq.tracks
               if track_ids is None or t.id in track_ids]

    for track in targets:
        addr = {"sequence_id": sequence_id, "track_id": track.id}
        # phase 1: remove / trim / split everything intersecting the range
        for snap in [(c.id, c.start, c.end) for c in track.clips]:
            cid, cstart, cend = snap
            if cend <= t0 or cstart >= t1:
                continue
            if cstart >= t0 and cend <= t1:                 # fully inside
                b.do(RemoveClip(**addr, clip_id=cid))
            elif cstart < t0 and cend > t1:                 # spans whole range
                mid = new_id()
                b.do(SplitClip(**addr, clip_id=cid, at=t0, new_clip_id=mid))
                tail = new_id()
                b.do(SplitClip(**addr, clip_id=mid, at=t1, new_clip_id=tail))
                b.do(RemoveClip(**addr, clip_id=mid))
            elif cstart < t0:                               # overlaps left edge
                clip = b.sim.clip(sequence_id, track.id, cid)
                b.do(TrimClip(**addr, clip_id=cid, start=cstart,
                              duration=t0 - cstart, in_point=clip.in_point))
            else:                                           # overlaps right edge
                tail = new_id()
                b.do(SplitClip(**addr, clip_id=cid, at=t1, new_clip_id=tail))
                b.do(RemoveClip(**addr, clip_id=cid))
        # phase 2: close the gap — shift everything at/after t1 left
        movers = sorted((c for c in track.clips if c.start >= t1),
                        key=lambda c: c.start)
        for c in movers:
            b.do(MoveClip(**addr, clip_id=c.id, start=c.start - shift))

    return b.composite()


def set_transitions(doc: Document, sequence_id: str, kind: str = "fade",
                    duration_s: float = 0.5,
                    track_ids: list[str] | None = None) -> CompositeOp | None:
    """Set (or with duration_s=0 clear) a transition into the next clip on
    every video-track boundary, as one changeset. Transitions live as plain
    clip properties — non-destructive document data the exporter reads; the
    render layer validates the kind against its transition library."""
    if duration_s < 0:
        raise OpError("transition duration must be >= 0")
    b = _Builder(doc)
    seq = b.sim.sequence(sequence_id)
    for track in seq.tracks:
        if track.kind != "video" or (track_ids and track.id not in track_ids):
            continue
        for clip in track.clips[:-1]:  # a transition leads INTO the next clip
            addr = {"sequence_id": sequence_id, "track_id": track.id,
                    "clip_id": clip.id, "name": "transition"}
            if duration_s == 0:
                if "transition" in clip.properties:
                    b.do(SetClipProperty(**addr, prop=None))
            else:
                b.do(SetClipProperty(**addr, prop={
                    "value": {"kind": kind, "duration_s": float(duration_s)},
                    "keyframes": []}))
    return b.composite() if b.ops else None


def cut_spans(doc: Document, sequence_id: str, spans: list[tuple[int, int]],
              track_ids: list[str] | None = None) -> CompositeOp:
    """Ripple-delete several timeline spans as one atomic changeset.
    Spans are processed right-to-left so earlier coordinates stay valid."""
    work = doc.copy()
    parts: list[Op] = []
    for t0, t1 in sorted(spans, key=lambda s: s[0], reverse=True):
        comp = ripple_delete(work, sequence_id, t0, t1, track_ids)
        comp.apply(work)
        parts.append(comp)
    return CompositeOp.build(parts)
