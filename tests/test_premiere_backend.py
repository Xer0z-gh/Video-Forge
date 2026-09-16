"""Backend for the Premiere×Opus shell: track mute/lock, muted-track export
semantics, range-request media serving, and the clips (Opus) service APIs."""

import http.client
import threading
import time

import pytest

from kernel_helpers import base_doc, sans_rev
from videoforge.core import EditSession
from videoforge.core.importer import from_pipeline_project
from videoforge.core.ops import MoveClip, OpError, SetTrackFlag, TrimClip
from videoforge.core.timebase import s_to_ticks
from videoforge.export import (audio_track_muted, clip_color_values,
                               plan_segments, video_track_muted)
from videoforge.media import MediaError
from videoforge.project import Brief, Project, Scene, WordTiming
from videoforge.shell import KernelService, ServiceError
from videoforge.shell.jobs import RenderQueue
from videoforge.shell.server import make_server, parse_range

ADDR = {"sequence_id": "seq1", "track_id": "v1"}


def talk_doc():
    return from_pipeline_project(Project(
        brief=Brief(topic="premiere backend"),
        scenes=[Scene(id=1, title="One",
                      narration="Why do you always charge hourly for work.",
                      video_path="c1.mp4", duration=4.0,
                      words=[WordTiming(w, 0.2 + i * 0.42, 0.2 + i * 0.42 + 0.35, )
                             for i, w in enumerate(
                                 "Why do you always charge hourly for work.".split())]),
               Scene(id=2, title="Two",
                     narration="Value pricing changes everything for freelancers today.",
                     video_path="c2.mp4", duration=4.0,
                     words=[WordTiming(w, 0.2 + i * 0.45, 0.2 + i * 0.45 + 0.38)
                            for i, w in enumerate(
                                "Value pricing changes everything for freelancers today.".split())])]))


# ------------------------------------------------------- track mute / lock

def test_set_track_flag_roundtrip_and_unknown_flag():
    doc = base_doc()
    before = sans_rev(doc.to_dict())
    inv = SetTrackFlag(**ADDR, flag="muted", value=True).apply(doc)
    assert doc.track("seq1", "v1").muted is True
    inv.apply(doc)
    assert sans_rev(doc.to_dict()) == before
    with pytest.raises(OpError, match="unknown track flag"):
        SetTrackFlag(**ADDR, flag="hidden", value=True).apply(doc)


def test_locked_track_rejects_clip_mutations_until_unlocked():
    doc = base_doc()
    SetTrackFlag(**ADDR, flag="locked", value=True).apply(doc)
    with pytest.raises(OpError, match="locked"):
        MoveClip(**ADDR, clip_id="c3", start=s_to_ticks(20)).apply(doc)
    with pytest.raises(OpError, match="locked"):
        TrimClip(**ADDR, clip_id="c1", start=0,
                 duration=s_to_ticks(1), in_point=0).apply(doc)
    SetTrackFlag(**ADDR, flag="locked", value=False).apply(doc)  # unlock allowed
    MoveClip(**ADDR, clip_id="c3", start=s_to_ticks(20)).apply(doc)


def test_muted_track_export_semantics():
    doc = talk_doc()
    seq = doc.sequences[doc.root_sequence_id]
    video, audio = seq.tracks
    assert not video_track_muted(seq) and not audio_track_muted(seq)
    audio.muted = True
    assert audio_track_muted(seq)
    # planning still works from the video track
    segments, _ = plan_segments(doc)
    assert len(segments) == 2
    video.muted = True
    with pytest.raises(MediaError, match="unmuted"):
        plan_segments(doc)  # everything muted -> nothing to export


# --------------------------------------------------------- media serving

def test_parse_range_table():
    assert parse_range(None, 1000) is None
    assert parse_range("bytes=0-99", 1000) == (0, 99)
    assert parse_range("bytes=100-", 1000) == (100, 999)
    assert parse_range("bytes=-200", 1000) == (800, 999)
    assert parse_range("bytes=0-9999", 1000) == (0, 999)   # end clamped
    assert parse_range("bytes=1000-", 1000) is None        # unsatisfiable
    assert parse_range("bytes=50-40", 1000) is None        # inverted
    assert parse_range("garbage", 1000) is None
    assert parse_range("bytes=a-b", 1000) is None


def test_media_endpoint_full_ranged_and_404(tmp_path):
    payload = b"0123456789abcdef" * 64
    media = tmp_path / "src.mp4"
    media.write_bytes(payload)
    doc = base_doc()
    doc.assets["asset1"].path = str(media)
    service = KernelService(EditSession(doc), project_dir=tmp_path)
    server = make_server(service, port=0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def get(path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", path, headers=headers or {})
        resp = conn.getresponse()
        body = resp.read()
        conn.close()
        return resp, body

    try:
        resp, body = get("/media/asset1")
        assert resp.status == 200
        assert resp.getheader("Accept-Ranges") == "bytes"
        assert body == payload
        resp, body = get("/media/asset1", {"Range": "bytes=16-31"})
        assert resp.status == 206
        assert resp.getheader("Content-Range") == f"bytes 16-31/{len(payload)}"
        assert body == payload[16:32]
        resp, _ = get("/media/doesnotexist")
        assert resp.status == 404
    finally:
        server.shutdown()
        server.server_close()


# ------------------------------------------------------ clips service API

def test_analyze_clips_returns_scored_windows():
    service = KernelService(EditSession(talk_doc()))
    out = service.analyze_clips({"min_s": 3, "max_s": 9, "count": 4})
    assert out["clips"], "expected at least one candidate"
    for c in out["clips"]:
        assert 0 <= c["display_score"] <= 100
        assert c["t0_s"] < c["t1_s"]
        assert c["title"]
    starts = [c["t0_s"] for c in out["clips"]]
    assert starts == sorted(starts)  # time-ordered


def test_analyze_clips_needs_transcript_and_valid_params():
    service = KernelService(EditSession(base_doc()))  # no words
    with pytest.raises(ServiceError, match="transcript"):
        service.analyze_clips({})
    svc2 = KernelService(EditSession(talk_doc()))
    with pytest.raises(ServiceError, match="min_s"):
        svc2.analyze_clips({"min_s": 30, "max_s": 10})


def test_export_clip_submits_windowed_job(tmp_path):
    captured = {}

    def runner(job, doc, project_dir):
        captured["params"] = job.params
        return {"duration_s": 5.0, "segments": 1}

    service = KernelService(EditSession(talk_doc()), project_dir=tmp_path,
                            render_queue=RenderQueue(runner=runner))
    out = service.export_clip({"t0_s": 1.0, "t1_s": 6.0})
    assert "clip_01" in out["job"]["output"]
    deadline = time.time() + 3
    while "params" not in captured and time.time() < deadline:
        time.sleep(0.02)
    assert captured["params"]["window"] == [s_to_ticks(1.0), s_to_ticks(6.0)]
    assert captured["params"]["preset"] == "shorts"
    assert captured["params"]["captions"] == "karaoke"


def test_export_clip_validates_range_and_mode(tmp_path):
    service = KernelService(EditSession(talk_doc()), project_dir=tmp_path,
                            render_queue=RenderQueue(runner=lambda *a: {}))
    with pytest.raises(ServiceError, match="outside"):
        service.export_clip({"t0_s": 2.0, "t1_s": 999.0})
    with pytest.raises(ServiceError, match="t0_s"):
        service.export_clip({})
    embedded = KernelService(EditSession(talk_doc()))
    with pytest.raises(ServiceError, match="embedded"):
        embedded.export_clip({"t0_s": 0, "t1_s": 1})


def test_analyze_clips_query_steers_selection():
    service = KernelService(EditSession(talk_doc()))
    base = service.analyze_clips({"min_s": 3, "max_s": 9, "count": 2})
    steered = service.analyze_clips({"min_s": 3, "max_s": 9, "count": 2,
                                     "query": "freelancers pricing"})
    hit = [c for c in steered["clips"]
           if any(r.startswith("matches") for r in c["reasons"])]
    assert hit, "expected a query-matched candidate to surface"
    assert "pricing" in hit[0]["text"].lower()
    # the boost raises the matched window's score above its unsteered self
    same = [c for c in base["clips"] if c["t0_s"] == hit[0]["t0_s"]]
    if same:
        assert hit[0]["score"] > same[0]["score"]


def test_start_render_accepts_in_out_window(tmp_path):
    captured = {}

    def runner(job, doc, project_dir):
        captured["params"] = job.params
        return {"duration_s": 2.0, "segments": 1}

    service = KernelService(EditSession(talk_doc()), project_dir=tmp_path,
                            render_queue=RenderQueue(runner=runner))
    out = service.start_render({"preset": "youtube", "captions": "none",
                                "t0_s": 1.0, "t1_s": 3.0})
    assert "_1s_" in out["job"]["output"]
    deadline = time.time() + 3
    while "params" not in captured and time.time() < deadline:
        time.sleep(0.02)
    assert captured["params"]["window"] == [s_to_ticks(1.0), s_to_ticks(3.0)]
    with pytest.raises(ServiceError, match="outside"):
        service.start_render({"t0_s": 5.0, "t1_s": 500.0})
    # no range params -> whole-sequence render, window explicit None
    out = service.start_render({})
    deadline = time.time() + 3
    while service.jobs()["renders"]["active"] and time.time() < deadline:
        time.sleep(0.02)
    assert captured["params"]["window"] is None


def test_set_transition_edit_roundtrip():
    service = KernelService(EditSession(talk_doc()))
    st = service.state()
    video = st["sequence"]["tracks"][0]
    tid, cid = video["id"], video["clips"][0]["id"]
    assert video["clips"][0]["transition"] is None

    out = service.run_edit("set_transition",
                           {"track_id": tid, "clip_id": cid,
                            "kind": "dissolve", "duration_s": 0.4})
    got = out["sequence"]["tracks"][0]["clips"][0]["transition"]
    assert got == {"kind": "dissolve", "duration_s": 0.4}
    assert out["undo_depth"] == 1  # journaled like any edit

    out = service.run_edit("set_transition",
                           {"track_id": tid, "clip_id": cid, "duration_s": 0})
    assert out["sequence"]["tracks"][0]["clips"][0]["transition"] is None
    assert out["message"] == "transition cleared"
    # clearing again is a friendly no-op, not an error or a journal entry
    out = service.run_edit("set_transition",
                           {"track_id": tid, "clip_id": cid, "duration_s": 0})
    assert out["message"] == "no transition to clear"
    assert out["undo_depth"] == 2


def test_set_transition_validation():
    service = KernelService(EditSession(talk_doc()))
    st = service.state()
    video, audio = st["sequence"]["tracks"][0], st["sequence"]["tracks"][1]
    last_clip = video["clips"][-1]["id"]
    with pytest.raises(ServiceError, match="last clip"):
        service.run_edit("set_transition",
                         {"track_id": video["id"], "clip_id": last_clip})
    with pytest.raises(ServiceError, match="video clips"):
        service.run_edit("set_transition",
                         {"track_id": audio["id"],
                          "clip_id": audio["clips"][0]["id"]})
    with pytest.raises(ServiceError, match="unknown transition kind"):
        service.run_edit("set_transition",
                         {"track_id": video["id"],
                          "clip_id": video["clips"][0]["id"],
                          "kind": "explode", "duration_s": 0.5})
    with pytest.raises(ServiceError, match=">= 0"):
        service.run_edit("set_transition",
                         {"track_id": video["id"],
                          "clip_id": video["clips"][0]["id"],
                          "duration_s": -1})
    with pytest.raises(ServiceError, match="no clip"):
        service.run_edit("set_transition",
                         {"track_id": video["id"], "clip_id": "ghost"})


# ------------------------------------------------------- color grading

def test_set_color_adds_effect_and_renders_filters():
    service = KernelService(EditSession(talk_doc()))
    seq = service.state()["sequence"]
    tid = seq["tracks"][0]["id"]
    cid = seq["tracks"][0]["clips"][0]["id"]
    assert seq["tracks"][0]["clips"][0]["color"] is None
    out = service.run_edit("set_color", {"track_id": tid, "clip_id": cid,
                                         "exposure": 0.2, "saturation": 1.4,
                                         "temperature": 8000})
    assert out["message"] == "color grade"
    color = out["sequence"]["tracks"][0]["clips"][0]["color"]
    assert color["exposure"] == pytest.approx(0.2)
    assert color["saturation"] == pytest.approx(1.4)
    assert out["undo_depth"] == 1
    # the grade compiles into the render filtergraph
    segs, _ = plan_segments(service.doc)
    vf = " ".join(segs[0].video_filters)
    assert "eq=" in vf and "brightness=0.2" in vf
    assert "colorbalance=" in vf          # temperature != 6500


def test_set_color_clamps_and_resets():
    service = KernelService(EditSession(talk_doc()))
    seq = service.state()["sequence"]
    tid = seq["tracks"][0]["id"]
    cid = seq["tracks"][0]["clips"][0]["id"]
    # out-of-range values are clamped to the documented bounds
    out = service.run_edit("set_color", {"track_id": tid, "clip_id": cid,
                                         "exposure": 5.0, "contrast": -3})
    color = out["sequence"]["tracks"][0]["clips"][0]["color"]
    assert color["exposure"] == pytest.approx(1.0)   # clamped
    assert color["contrast"] == pytest.approx(0.0)   # clamped
    # resetting every value to neutral removes the effect entirely
    out = service.run_edit("set_color", {
        "track_id": tid, "clip_id": cid, "exposure": 0.0, "contrast": 1.0,
        "saturation": 1.0, "gamma": 1.0, "temperature": 6500})
    assert out["message"] == "color reset"
    assert out["sequence"]["tracks"][0]["clips"][0]["color"] is None


def test_set_color_rejects_audio_clips():
    # a grade on an audio clip would journal but never render (only video
    # segments compile color filters), so it must be refused up front
    service = KernelService(EditSession(talk_doc()))
    audio = service.state()["sequence"]["tracks"][1]
    with pytest.raises(ServiceError, match="video clips"):
        service.run_edit("set_color", {"track_id": audio["id"],
                                       "clip_id": audio["clips"][0]["id"],
                                       "exposure": 0.2})


def test_finite_guards_against_silent_loudnorm():
    from videoforge.export import _finite
    assert _finite("-14.2") and _finite(0) and _finite("-70.0")
    assert not _finite("-inf") and not _finite("inf")
    assert not _finite("nan") and not _finite(None) and not _finite("x")


def test_ungraded_clip_emits_no_color_filters():
    service = KernelService(EditSession(talk_doc()))
    segs, _ = plan_segments(service.doc)
    for s in segs:
        vf = " ".join(s.video_filters)
        assert "eq=" not in vf and "colorbalance=" not in vf
    assert clip_color_values(service.doc.sequences[
        service.doc.root_sequence_id].tracks[0].clips[0]) is None


# --------------------------------------------------- A/V-linked clips

def _linked_pair(service, i=0):
    """The i-th video clip + its audio partner (same link_group)."""
    seq = service.state()["sequence"]
    v = seq["tracks"][0]["clips"][i]
    grp = v["link_group"]
    assert grp is not None
    a = next(c for c in seq["tracks"][1]["clips"] if c["link_group"] == grp)
    return seq["tracks"][0]["id"], v, seq["tracks"][1]["id"], a


def test_importer_pairs_audio_and_video():
    service = KernelService(EditSession(talk_doc()))
    seq = service.state()["sequence"]
    vgroups = [c["link_group"] for c in seq["tracks"][0]["clips"]]
    agroups = [c["link_group"] for c in seq["tracks"][1]["clips"]]
    assert all(g is not None for g in vgroups)
    assert vgroups == agroups          # each scene's V and A share a group
    assert len(set(vgroups)) == len(vgroups)  # distinct per scene


def test_linked_move_shifts_both_tracks():
    service = KernelService(EditSession(talk_doc()))
    vtid, v, atid, a = _linked_pair(service, 1)  # last clip -> free space ahead
    out = service.run_edit("move", {"track_id": vtid, "clip_id": v["id"],
                                    "start_s": v["start_s"] + 1.0})
    assert "linked" in out["message"]
    seq = out["sequence"]
    v2 = next(c for c in seq["tracks"][0]["clips"] if c["id"] == v["id"])
    a2 = next(c for c in seq["tracks"][1]["clips"] if c["id"] == a["id"])
    assert v2["start_s"] == pytest.approx(a2["start_s"])  # audio followed video
    assert v2["start_s"] == pytest.approx(v["start_s"] + 1.0)


def test_linked_trim_keeps_av_in_sync():
    service = KernelService(EditSession(talk_doc()))
    vtid, v, atid, a = _linked_pair(service)
    out = service.run_edit("trim", {"track_id": vtid, "clip_id": v["id"],
                                    "duration_s": v["duration_s"] - 0.5})
    seq = out["sequence"]
    v2 = next(c for c in seq["tracks"][0]["clips"] if c["id"] == v["id"])
    a2 = next(c for c in seq["tracks"][1]["clips"] if c["id"] == a["id"])
    assert v2["duration_s"] == pytest.approx(a2["duration_s"])


def test_linked_split_regroups_halves():
    service = KernelService(EditSession(talk_doc()))
    vtid, v, atid, a = _linked_pair(service)
    at = v["start_s"] + 1.5
    out = service.run_edit("split", {"track_id": vtid, "clip_id": v["id"],
                                     "at_s": at})
    seq = out["sequence"]
    vgrp = {c["id"]: c["link_group"] for c in seq["tracks"][0]["clips"]}
    agrp = {c["id"]: c["link_group"] for c in seq["tracks"][1]["clips"]}
    # audio was split too (now 3 clips on each track)
    assert len(seq["tracks"][1]["clips"]) == 3
    # left video half still shares a group with an audio clip; the right
    # half is in a DIFFERENT (fresh) group, also shared with an audio clip
    v_left = v["id"]
    left_grp = vgrp[v_left]
    right_grps = {g for cid, g in vgrp.items() if cid != v_left and g != left_grp}
    assert right_grps                       # a new group exists
    assert set(agrp.values()) >= {left_grp} | right_grps  # audio mirrors both


def test_unlinked_flag_moves_only_one_track():
    service = KernelService(EditSession(talk_doc()))
    vtid, v, atid, a = _linked_pair(service, 1)
    out = service.run_edit("move", {"track_id": vtid, "clip_id": v["id"],
                                    "start_s": v["start_s"] + 1.0,
                                    "linked": False})
    assert out["message"] == "move"        # not "(linked)"
    seq = out["sequence"]
    a2 = next(c for c in seq["tracks"][1]["clips"] if c["id"] == a["id"])
    assert a2["start_s"] == pytest.approx(a["start_s"])  # audio stayed put


def test_set_track_edit_and_media_asset_in_state(tmp_path):
    service = KernelService(EditSession(talk_doc()), project_dir=tmp_path)
    state = service.state()
    assert state["media_asset"] is None  # two distinct assets -> no monitor
    doc2 = base_doc()
    svc2 = KernelService(EditSession(doc2), project_dir=tmp_path)
    assert svc2.state()["media_asset"] == "asset1"  # single source

    tid = state["sequence"]["tracks"][1]["id"]
    out = service.run_edit("set_track", {"track_id": tid,
                                         "flag": "muted", "value": True})
    assert out["sequence"]["tracks"][1]["muted"] is True
    assert out["undo_depth"] == 1  # journaled + undoable like any edit
