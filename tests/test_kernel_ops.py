import pytest

from kernel_helpers import base_doc, sans_rev
from videoforge.core.model import Sequence, Track
from videoforge.core.ops import (AddSequence, CompositeOp, InsertClip, MoveClip,
                                 OpError, RemoveAsset, RemoveClip, RemoveKeyframe,
                                 SetClipProperty, SetKeyframe, SplitClip, TrimClip)
from videoforge.core.timebase import s_to_ticks

ADDR = {"sequence_id": "seq1", "track_id": "v1"}


def clip_payload(cid, start_s, dur_s, ref="asset1"):
    return {"id": cid, "source": {"type": "asset", "ref": ref},
            "start": s_to_ticks(start_s), "duration": s_to_ticks(dur_s)}


def test_insert_apply_and_inverse_roundtrip():
    doc = base_doc()
    before = sans_rev(doc.to_dict())
    op = InsertClip(**ADDR, clip=clip_payload("cX", 11.0, 1.0))
    inverse = op.apply(doc)
    assert doc.clip("seq1", "v1", "cX").duration == s_to_ticks(1.0)
    inverse.apply(doc)
    assert sans_rev(doc.to_dict()) == before


def test_insert_rejects_overlap():
    doc = base_doc()
    with pytest.raises(OpError, match="overlaps"):
        InsertClip(**ADDR, clip=clip_payload("cX", 1.0, 2.0)).apply(doc)


def test_insert_rejects_missing_asset():
    doc = base_doc()
    with pytest.raises(OpError, match="missing asset"):
        InsertClip(**ADDR, clip=clip_payload("cX", 11.0, 1.0, ref="nope")).apply(doc)


def test_nested_sequence_ok_but_cycle_rejected():
    doc = base_doc()
    AddSequence(sequence=Sequence(id="seq2", name="Nested",
                                  tracks=[Track(id="v2", kind="video")]).to_dict()
                ).apply(doc)
    # seq2 nested inside seq1: fine
    InsertClip(**ADDR, clip={"id": "n1", "source": {"type": "sequence", "ref": "seq2"},
                             "start": s_to_ticks(11), "duration": s_to_ticks(2)}).apply(doc)
    # seq1 nested inside seq2: cycle
    with pytest.raises(OpError, match="cycle"):
        InsertClip(sequence_id="seq2", track_id="v2",
                   clip={"id": "n2", "source": {"type": "sequence", "ref": "seq1"},
                         "start": 0, "duration": s_to_ticks(2)}).apply(doc)


def test_add_sequence_as_new_root_is_invertible():
    # regression: the inverse of AddSequence(set_root=True) must restore the
    # PREVIOUS root, and the root-removal guard must not block the undo
    doc = base_doc()  # root is seq1
    before = sans_rev(doc.to_dict())
    op = AddSequence(sequence=Sequence(id="seq2", name="New",
                                       tracks=[Track(id="v2", kind="video")]).to_dict(),
                     set_root=True)
    inverse = op.apply(doc)
    assert doc.root_sequence_id == "seq2"
    inverse.apply(doc)
    assert sans_rev(doc.to_dict()) == before
    assert doc.root_sequence_id == "seq1"


def test_add_first_sequence_roundtrip_restores_empty_root():
    from videoforge.core.model import Document
    doc = Document(id="d", name="empty")
    op = AddSequence(sequence=Sequence(id="s1", name="Only",
                                       tracks=[]).to_dict())
    inverse = op.apply(doc)
    assert doc.root_sequence_id == "s1"
    inverse.apply(doc)
    assert doc.root_sequence_id is None
    assert doc.sequences == {}


def test_remove_root_sequence_still_guarded_for_users():
    doc = base_doc()
    AddSequence(sequence=Sequence(id="seq2", name="Other",
                                  tracks=[]).to_dict()).apply(doc)
    from videoforge.core.ops import RemoveSequence
    with pytest.raises(OpError, match="root"):
        RemoveSequence(sequence_id="seq1").apply(doc)


def test_remove_referenced_asset_rejected():
    doc = base_doc()
    with pytest.raises(OpError, match="referenced"):
        RemoveAsset(asset_id="asset1").apply(doc)


def test_move_within_and_across_tracks():
    doc = base_doc()
    doc.sequences["seq1"].tracks.append(Track(id="v2", kind="video"))
    doc.sequences["seq1"].tracks.append(Track(id="a1", kind="audio"))
    before = sans_rev(doc.to_dict())

    inv = MoveClip(**ADDR, clip_id="c3", start=s_to_ticks(20)).apply(doc)
    assert doc.clip("seq1", "v1", "c3").start == s_to_ticks(20)
    inv.apply(doc)
    assert sans_rev(doc.to_dict()) == before

    inv = MoveClip(**ADDR, clip_id="c3", start=s_to_ticks(0),
                   to_track_id="v2").apply(doc)
    assert doc.clip("seq1", "v2", "c3").start == 0
    inv.apply(doc)
    assert sans_rev(doc.to_dict()) == before

    with pytest.raises(OpError, match="overlaps"):
        MoveClip(**ADDR, clip_id="c1", start=s_to_ticks(2.5)).apply(doc)
    with pytest.raises(OpError, match="audio"):
        MoveClip(**ADDR, clip_id="c1", start=0, to_track_id="a1").apply(doc)


def test_trim_inverse():
    doc = base_doc()
    before = sans_rev(doc.to_dict())
    inv = TrimClip(**ADDR, clip_id="c2", start=s_to_ticks(2.0),
                   duration=s_to_ticks(1.5), in_point=s_to_ticks(0.5)).apply(doc)
    c2 = doc.clip("seq1", "v1", "c2")
    assert (c2.duration, c2.in_point) == (s_to_ticks(1.5), s_to_ticks(0.5))
    inv.apply(doc)
    assert sans_rev(doc.to_dict()) == before


def test_split_geometry_keyframes_and_inverse():
    doc = base_doc()
    SetKeyframe(**ADDR, clip_id="c3", name="opacity",
                t=s_to_ticks(1.0), value=0.2).apply(doc)
    SetKeyframe(**ADDR, clip_id="c3", name="opacity",
                t=s_to_ticks(3.0), value=0.9).apply(doc)
    before = sans_rev(doc.to_dict())

    # c3 spans 6..10s; split at 8s
    inv = SplitClip(**ADDR, clip_id="c3", at=s_to_ticks(8.0),
                    new_clip_id="c3b").apply(doc)
    left = doc.clip("seq1", "v1", "c3")
    right = doc.clip("seq1", "v1", "c3b")
    assert (left.start, left.duration) == (s_to_ticks(6), s_to_ticks(2))
    assert (right.start, right.duration) == (s_to_ticks(8), s_to_ticks(2))
    assert right.in_point == s_to_ticks(2.0)
    assert [k.t for k in left.properties["opacity"].keyframes] == [s_to_ticks(1.0)]
    assert [k.t for k in right.properties["opacity"].keyframes] == [s_to_ticks(1.0)]
    assert right.properties["opacity"].keyframes[0].value == 0.9

    inv.apply(doc)
    assert sans_rev(doc.to_dict()) == before


def test_split_outside_clip_rejected():
    doc = base_doc()
    with pytest.raises(OpError, match="outside"):
        SplitClip(**ADDR, clip_id="c1", at=s_to_ticks(2.0),
                  new_clip_id="x").apply(doc)


def test_keyframe_create_replace_remove_inverses():
    doc = base_doc()
    before = sans_rev(doc.to_dict())

    inv_create = SetKeyframe(**ADDR, clip_id="c1", name="opacity",
                             t=100, value=0.5).apply(doc)
    inv_replace = SetKeyframe(**ADDR, clip_id="c1", name="opacity",
                              t=100, value=0.8).apply(doc)
    assert doc.clip("seq1", "v1", "c1").properties["opacity"].keyframes[0].value == 0.8
    inv_replace.apply(doc)
    assert doc.clip("seq1", "v1", "c1").properties["opacity"].keyframes[0].value == 0.5
    inv_create.apply(doc)  # removes the auto-created property entirely
    assert sans_rev(doc.to_dict()) == before

    with pytest.raises(OpError):
        RemoveKeyframe(**ADDR, clip_id="c1", name="opacity", t=100).apply(doc)


def test_set_clip_property_set_and_remove():
    doc = base_doc()
    before = sans_rev(doc.to_dict())
    inv = SetClipProperty(**ADDR, clip_id="c1", name="volume",
                          prop={"value": 0.5, "keyframes": []}).apply(doc)
    assert doc.clip("seq1", "v1", "c1").properties["volume"].value == 0.5
    inv.apply(doc)
    assert sans_rev(doc.to_dict()) == before


def test_composite_rolls_back_atomically():
    doc = base_doc()
    before = sans_rev(doc.to_dict())
    bad = CompositeOp.build([
        RemoveClip(**ADDR, clip_id="c1"),
        RemoveClip(**ADDR, clip_id="does-not-exist"),
    ])
    with pytest.raises(OpError):
        bad.apply(doc)
    assert sans_rev(doc.to_dict()) == before  # first removal rolled back
