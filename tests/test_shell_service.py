"""KernelService — the editor API the HTTP shell is a thin adapter over.
Tested directly (no HTTP), the way the shell logic is actually exercised."""

import pytest

from kernel_helpers import base_doc
from videoforge.core import EditSession
from videoforge.core.importer import from_pipeline_project
from videoforge.shell import KernelService, ServiceError
from videoforge.project import Brief, Project, Scene, WordTiming


def talk_doc():
    return from_pipeline_project(Project(
        brief=Brief(topic="shell test"),
        scenes=[
            Scene(id=1, title="One", narration="Hello um world.",
                  video_path="clips/s1.mp4", duration=1.65,
                  words=[WordTiming("Hello", 0.10, 0.50),
                         WordTiming("um", 0.60, 0.80),
                         WordTiming("world.", 0.90, 1.30)]),
            Scene(id=2, title="Two", narration="Second scene.",
                  video_path="clips/s2.mp4", duration=2.00,
                  words=[WordTiming("Second", 0.05, 0.45),
                         WordTiming("scene.", 0.50, 0.90)]),
        ],
    ))


def svc(doc):
    return KernelService(EditSession(doc))


def test_state_shape_uses_seconds():
    s = svc(talk_doc()).state()
    assert s["sequence"]["duration_s"] == pytest.approx(3.65)
    assert [t["kind"] for t in s["sequence"]["tracks"]] == ["video", "audio"]
    assert s["undo_depth"] == 0 and s["redo_depth"] == 0
    first = s["sequence"]["tracks"][0]["clips"][0]
    assert first["start_s"] == 0 and first["duration_s"] == pytest.approx(1.65)
    assert [w["text"] for w in s["transcript"]][:3] == ["Hello", "um", "world."]


def test_remove_fillers_edit_updates_state_and_message():
    service = svc(talk_doc())
    s = service.run_edit("remove_fillers", {})
    assert "1 filler" in s["message"]
    assert "um" not in [w["text"] for w in s["transcript"]]
    assert s["undo_depth"] == 1
    assert s["sequence"]["duration_s"] == pytest.approx(3.65 - 0.20)


def test_remove_fillers_when_none_reports_message_not_error():
    doc = from_pipeline_project(Project(
        brief=Brief(topic="clean"),
        scenes=[Scene(id=1, title="a", narration="No fillers here.",
                      video_path="c.mp4", duration=1.0,
                      words=[WordTiming("No", 0.0, 0.3),
                             WordTiming("fillers", 0.3, 0.7),
                             WordTiming("here.", 0.7, 1.0)])]))
    s = svc(doc).run_edit("remove_fillers", {})
    assert "no filler" in s["message"].lower()
    assert s["undo_depth"] == 0


def test_undo_redo_roundtrip_through_service():
    service = svc(talk_doc())
    d0 = service.state()["sequence"]["duration_s"]
    service.run_edit("remove_fillers", {})
    d1 = service.state()["sequence"]["duration_s"]
    assert d1 < d0
    back = service.undo()
    assert back["sequence"]["duration_s"] == pytest.approx(d0)
    assert back["redo_depth"] == 1
    fwd = service.redo()
    assert fwd["sequence"]["duration_s"] == pytest.approx(d1)


def test_undo_at_bottom_is_message_not_error():
    s = svc(talk_doc()).undo()
    assert "nothing to undo" in s["message"]


def test_cut_words_by_index():
    service = svc(talk_doc())
    # index 1 is "um"
    s = service.run_edit("cut_words", {"indices": [1]})
    assert "cut 1 word" in s["message"]
    assert "um" not in [w["text"] for w in s["transcript"]]


def test_cut_words_stale_index_raises_service_error():
    with pytest.raises(ServiceError, match="stale"):
        svc(talk_doc()).run_edit("cut_words", {"indices": [999]})
    with pytest.raises(ServiceError, match="stale"):
        svc(talk_doc()).run_edit("cut_words", {"indices": [-1]})
    with pytest.raises(ServiceError, match="integers"):
        svc(talk_doc()).run_edit("cut_words", {"indices": ["um"]})


def test_split_via_service():
    service = svc(talk_doc())
    tid = service.state()["sequence"]["tracks"][0]["id"]
    cid = service.state()["sequence"]["tracks"][0]["clips"][0]["id"]
    s = service.run_edit("split", {"track_id": tid, "clip_id": cid, "at_s": 0.8})
    assert s["message"].startswith("split")  # talk_doc clips are A/V-linked
    starts = sorted(c["start_s"] for c in s["sequence"]["tracks"][0]["clips"])
    assert starts[:2] == pytest.approx([0.0, 0.8])


def test_move_rejection_is_service_error():
    doc = base_doc()  # c1 [0,2) c2 [2,5); moving c1 onto c2 overlaps
    service = KernelService(EditSession(doc))
    with pytest.raises(ServiceError, match="overlap"):
        service.run_edit("move", {"track_id": "v1", "clip_id": "c1", "start_s": 2.5})


def test_unknown_edit_raises():
    with pytest.raises(ServiceError, match="unknown edit"):
        svc(talk_doc()).run_edit("bogus", {})


def test_dispatch_raw_bad_op_is_service_error():
    with pytest.raises(ServiceError):
        svc(talk_doc()).dispatch_raw({"kind": "not_a_real_op", "payload": {}})


def test_ripple_delete_edit():
    service = svc(talk_doc())
    d0 = service.state()["sequence"]["duration_s"]
    s = service.run_edit("ripple_delete", {"t0_s": 0.5, "t1_s": 1.0})
    assert s["sequence"]["duration_s"] == pytest.approx(d0 - 0.5)


# ---- copilot lifecycle ----

def test_suggest_returns_previewable_changesets():
    service = svc(talk_doc())
    out = service.suggest()
    kinds = {c["source"].get("detector") for c in out["changesets"]}
    assert "fillers" in kinds
    for c in out["changesets"]:
        assert c["preview"]["after"]["duration_s"] <= c["preview"]["before"]["duration_s"]


def test_apply_changeset_dispatches_and_is_undoable():
    service = svc(talk_doc())
    d0 = service.state()["sequence"]["duration_s"]
    cs = next(c for c in service.suggest()["changesets"]
              if c["source"].get("detector") == "fillers")
    applied = service.apply_changeset(cs["id"])
    assert "applied:" in applied["message"]
    assert applied["undo_depth"] == 1
    assert applied["sequence"]["duration_s"] < d0
    assert service.undo()["sequence"]["duration_s"] == pytest.approx(d0)


def test_reject_changeset_records_and_leaves_doc():
    import tempfile
    import json
    import os
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    os.close(fd)
    from pathlib import Path
    from videoforge.core import EditSession
    service = KernelService(EditSession(talk_doc()), memory_path=Path(path))
    d0 = service.state()["sequence"]["duration_s"]
    cs = service.suggest()["changesets"][0]
    out = service.reject_changeset(cs["id"])
    assert out["message"] == "dismissed"
    assert out["sequence"]["duration_s"] == d0  # unchanged
    recorded = [json.loads(ln) for ln in open(path) if ln.strip()]
    assert recorded and recorded[0]["accepted"] is False
    os.unlink(path)


def test_apply_unknown_changeset_is_service_error():
    with pytest.raises(ServiceError, match="not found"):
        svc(talk_doc()).apply_changeset("nope")


def test_compile_intent_without_llm_is_service_error():
    with pytest.raises(ServiceError, match="no LLM"):
        svc(talk_doc()).compile_intent("cut the intro")


def test_compile_intent_with_fixture_llm():
    import json
    from videoforge.core import EditSession
    from videoforge.providers.llm import FixtureProvider
    llm = FixtureProvider([json.dumps({"intents": [{"intent": "remove_fillers"}]})])
    service = KernelService(EditSession(talk_doc()), llm=llm)
    out = service.compile_intent("clean up the ums")
    assert out["changeset"] is not None
    # proposed, not yet applied
    assert out["undo_depth"] == 0
    applied = service.apply_changeset(out["changeset"]["id"])
    assert applied["undo_depth"] == 1
