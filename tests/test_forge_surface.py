"""Undo-across-restart and phrase search — the behaviors the forge CLI
leans on beyond what earlier kernel tests cover."""

from kernel_helpers import base_doc, sans_rev
from videoforge.core import EditSession
from videoforge.core.ops import MoveClip, TrimClip
from videoforge.core.timebase import s_to_ticks
from videoforge.core.transcript import TranscriptWord, find_phrase

ADDR = {"sequence_id": "seq1", "track_id": "v1"}


def words(*texts):
    return [TranscriptWord(t, i * 100, i * 100 + 80, "c1", "v1")
            for i, t in enumerate(texts)]


def test_undo_stack_survives_reopen(tmp_path):
    doc = base_doc()
    session = EditSession.create(doc, tmp_path)
    state0 = sans_rev(doc.to_dict())
    session.dispatch(TrimClip(**ADDR, clip_id="c1", start=0,
                              duration=s_to_ticks(1.0), in_point=0))
    state1 = sans_rev(doc.to_dict())
    session.dispatch(MoveClip(**ADDR, clip_id="c3", start=s_to_ticks(20)))

    reopened = EditSession.open(tmp_path)
    assert len(reopened.undo_stack) == 2
    assert reopened.undo()
    assert sans_rev(reopened.doc.to_dict()) == state1
    assert reopened.undo()
    assert sans_rev(reopened.doc.to_dict()) == state0


def test_undo_survives_reopen_even_after_checkpoint(tmp_path):
    """Regression: a checkpoint folds journal entries into the snapshot; the
    journaled inverses must still rebuild the undo stack on reopen."""
    doc = base_doc()
    session = EditSession.create(doc, tmp_path)
    state0 = sans_rev(doc.to_dict())
    session.dispatch(TrimClip(**ADDR, clip_id="c1", start=0,
                              duration=s_to_ticks(1.0), in_point=0))
    session.dispatch(MoveClip(**ADDR, clip_id="c3", start=s_to_ticks(20)))
    session.checkpoint()  # snapshot now covers both entries

    reopened = EditSession.open(tmp_path)
    assert len(reopened.undo_stack) == 2
    assert reopened.undo() and reopened.undo()
    assert sans_rev(reopened.doc.to_dict()) == state0


def test_undoing_an_undo_reapplies_after_reopen(tmp_path):
    doc = base_doc()
    session = EditSession.create(doc, tmp_path)
    session.dispatch(MoveClip(**ADDR, clip_id="c3", start=s_to_ticks(20)))
    moved = sans_rev(doc.to_dict())
    session.undo()

    reopened = EditSession.open(tmp_path)
    reopened.undo()  # last journal entry was the undo; undoing it re-applies
    assert sans_rev(reopened.doc.to_dict()) == moved


def test_find_phrase_normalizes_punctuation_and_case():
    t = words("Well,", "let", "me", "START", "over.", "Okay")
    hit = find_phrase(t, "let me start over")
    assert hit is not None
    assert [w.text for w in hit] == ["let", "me", "START", "over."]
    assert hit[0].start == 100


def test_find_phrase_missing_and_empty():
    t = words("alpha", "beta")
    assert find_phrase(t, "gamma") is None
    assert find_phrase(t, "   ") is None
    assert find_phrase(t, "alpha beta gamma") is None
