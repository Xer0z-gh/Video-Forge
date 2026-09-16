import json
import random

from kernel_helpers import base_doc, sans_rev
from videoforge.core import Document, EditSession, new_id
from videoforge.core.edits import insert_clip
from videoforge.core.ops import (MoveClip, SetClipProperty, SetKeyframe,
                                 SplitClip, TrimClip, op_from_dict)
from videoforge.core.timebase import s_to_ticks

ADDR = {"sequence_id": "seq1", "track_id": "v1"}


def _random_op(rng, doc):
    """Build a valid random op against the current document state."""
    seq = doc.sequences["seq1"]
    track = seq.tracks[0]
    choice = rng.choice(["insert", "trim", "move", "kf", "prop", "split"])
    clips = track.clips
    if choice == "insert" or not clips:
        start = seq.duration() + s_to_ticks(rng.uniform(0.1, 1.0))
        op, _ = insert_clip(doc, "seq1", "v1", {"type": "asset", "ref": "asset1"},
                            start, s_to_ticks(rng.uniform(0.5, 2.0)))
        return op
    clip = rng.choice(clips)
    if choice == "trim" and clip.duration > s_to_ticks(0.5):
        return TrimClip(**ADDR, clip_id=clip.id, start=clip.start,
                        duration=clip.duration - s_to_ticks(0.2),
                        in_point=clip.in_point)
    if choice == "move":
        last = max(clips, key=lambda c: c.end)
        return MoveClip(**ADDR, clip_id=last.id,
                        start=seq.duration() + s_to_ticks(1.0))
    if choice == "kf":
        return SetKeyframe(**ADDR, clip_id=clip.id, name="opacity",
                           t=rng.randrange(0, clip.duration), value=rng.random())
    if choice == "prop":
        return SetClipProperty(**ADDR, clip_id=clip.id, name="volume",
                               prop={"value": rng.random(), "keyframes": []})
    if choice == "split" and clip.duration > s_to_ticks(1.0):
        return SplitClip(**ADDR, clip_id=clip.id,
                         at=clip.start + clip.duration // 2, new_clip_id=new_id())
    # fallback keeps the fuzz stream flowing
    return SetClipProperty(**ADDR, clip_id=clip.id, name="volume",
                           prop={"value": rng.random(), "keyframes": []})


def test_fuzz_undo_redo_restores_exact_state():
    rng = random.Random(7)
    doc = base_doc()
    session = EditSession(doc)
    initial = sans_rev(doc.to_dict())

    for _ in range(60):
        session.dispatch(_random_op(rng, doc))
    final = sans_rev(doc.to_dict())
    assert final != initial

    while session.undo():
        pass
    assert sans_rev(doc.to_dict()) == initial

    while session.redo():
        pass
    assert sans_rev(doc.to_dict()) == final


def test_journal_replay_reconstructs_document(tmp_path):
    rng = random.Random(11)
    doc = base_doc()
    session = EditSession.create(doc, tmp_path)
    for _ in range(30):
        session.dispatch(_random_op(rng, doc))
    session.undo()
    session.undo()
    session.redo()

    reopened = EditSession.open(tmp_path)
    assert reopened.doc.to_dict() == doc.to_dict()
    assert reopened.doc.revision == doc.revision


def test_journal_survives_torn_tail_and_checkpoints(tmp_path):
    rng = random.Random(13)
    doc = base_doc()
    session = EditSession.create(doc, tmp_path)
    for _ in range(10):
        session.dispatch(_random_op(rng, doc))
    session.checkpoint()
    for _ in range(5):
        session.dispatch(_random_op(rng, doc))

    # simulate a crash mid-write: torn JSON on the final line
    with open(tmp_path / "journal.jsonl", "a", encoding="utf-8") as f:
        f.write('{"rev": 999, "op": {"kind": "trunc')

    reopened = EditSession.open(tmp_path)
    assert reopened.doc.to_dict() == doc.to_dict()


def test_dispatch_rejection_leaves_doc_untouched():
    doc = base_doc()
    session = EditSession(doc)
    before = doc.to_dict()
    import pytest

    from videoforge.core.ops import OpError, RemoveClip
    with pytest.raises(OpError):
        session.dispatch(RemoveClip(**ADDR, clip_id="ghost"))
    assert doc.to_dict() == before
    assert not session.undo_stack


def test_ops_serialize_roundtrip():
    doc = base_doc()
    op = TrimClip(**ADDR, clip_id="c1", start=0, duration=s_to_ticks(1.0),
                  in_point=0)
    wire = json.loads(json.dumps(op.to_dict()))
    doc2 = Document.from_dict(doc.to_dict())
    op.apply(doc)
    op_from_dict(wire).apply(doc2)
    assert doc.to_dict() == doc2.to_dict()
