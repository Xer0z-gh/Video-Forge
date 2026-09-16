import pytest

from kernel_helpers import base_doc, sans_rev
from videoforge.core import EditSession
from videoforge.core.edits import cut_spans, ripple_delete
from videoforge.core.ops import OpError
from videoforge.core.timebase import s_to_ticks

S = s_to_ticks


def layout(doc):
    return [(c.start, c.end) for c in doc.sequences["seq1"].tracks[0].clips]


def test_ripple_inside_one_clip():
    # clips: [0,2) [2,5) [6,10); delete [3,4)
    doc = base_doc()
    ripple_delete(doc, "seq1", S(3), S(4)).apply(doc)
    assert layout(doc) == [(0, S(2)), (S(2), S(3)), (S(3), S(4)), (S(5), S(9))]
    assert doc.sequences["seq1"].duration() == S(9)


def test_ripple_across_clip_boundary():
    # delete [1.5, 2.5): trims c1, cuts head of c2, shifts everything left 1s
    doc = base_doc()
    ripple_delete(doc, "seq1", S(1.5), S(2.5)).apply(doc)
    assert layout(doc) == [(0, S(1.5)), (S(1.5), S(4)), (S(5), S(9))]


def test_ripple_removes_fully_covered_clip():
    doc = base_doc()
    ripple_delete(doc, "seq1", S(2), S(5)).apply(doc)
    assert layout(doc) == [(0, S(2)), (S(3), S(7))]


def test_ripple_in_gap_only_shifts():
    # [5,6) is empty timeline between c2 and c3
    doc = base_doc()
    ripple_delete(doc, "seq1", S(5), S(6)).apply(doc)
    assert layout(doc) == [(0, S(2)), (S(2), S(5)), (S(5), S(9))]


def test_ripple_media_in_point_advances():
    doc = base_doc()
    ripple_delete(doc, "seq1", S(3), S(4)).apply(doc)
    tail = [c for c in doc.sequences["seq1"].tracks[0].clips
            if c.start == S(3)][0]
    # tail shows media from 2s into the original clip (clip began at t=2)
    assert tail.in_point == S(2)


def test_ripple_is_undoable_as_one_changeset():
    doc = base_doc()
    session = EditSession(doc)
    before = sans_rev(doc.to_dict())
    session.dispatch(ripple_delete(doc, "seq1", S(1.5), S(4.5)))
    assert sans_rev(doc.to_dict()) != before
    session.undo()
    assert sans_rev(doc.to_dict()) == before


def test_ripple_rejects_bad_range():
    doc = base_doc()
    with pytest.raises(OpError):
        ripple_delete(doc, "seq1", S(4), S(3))


def test_cut_spans_multiple_atomic():
    doc = base_doc()
    session = EditSession(doc)
    before = sans_rev(doc.to_dict())
    # two cuts inside c3 (6..10s)
    op = cut_spans(doc, "seq1", [(S(6.5), S(7.0)), (S(8.0), S(8.5))])
    session.dispatch(op)
    assert doc.sequences["seq1"].duration() == S(9)
    session.undo()
    assert sans_rev(doc.to_dict()) == before
