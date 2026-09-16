import pytest

from kernel_helpers import base_doc
from videoforge.core import EditSession
from videoforge.core.importer import from_pipeline_project
from videoforge.core.timebase import s_to_ticks
from videoforge.core.transcript import remove_fillers
from videoforge.export import (Segment, _resolve_media, build_filter_script,
                               plan_segments)
from videoforge.media import MediaError
from videoforge.project import Brief, Project, Scene, WordTiming

S = s_to_ticks


def imported_doc():
    return from_pipeline_project(Project(
        brief=Brief(topic="plan test"),
        scenes=[
            Scene(id=1, title="One", narration="Hello um world.",
                  video_path="clips/scene_01.mp4", duration=1.65,
                  words=[WordTiming("Hello", 0.10, 0.50),
                         WordTiming("um", 0.60, 0.80),
                         WordTiming("world.", 0.90, 1.30)]),
            Scene(id=2, title="Two", narration="Second scene.",
                  video_path="clips/scene_02.mp4", duration=2.00,
                  words=[WordTiming("Second", 0.05, 0.45),
                         WordTiming("scene.", 0.50, 0.90)]),
        ],
    ))


def test_plan_back_to_back_scenes():
    segments, warnings = plan_segments(imported_doc())
    assert warnings == []
    assert [(s.path, s.start_s, s.end_s) for s in segments] == [
        ("clips/scene_01.mp4", 0.0, 1.65),
        ("clips/scene_02.mp4", 0.0, 2.00),
    ]


def test_plan_reflects_transcript_cut():
    doc = imported_doc()
    op, n = remove_fillers(doc, doc.root_sequence_id)
    assert n == 1
    EditSession(doc).dispatch(op)
    segments, _ = plan_segments(doc)
    # scene 1 splits around the cut word (0.60-0.80s of its media)
    assert [(s.start_s, s.end_s) for s in segments] == [
        (0.0, 0.60), (0.80, 1.65), (0.0, 2.00)]
    assert abs(sum(s.length_s for s in segments) - (3.65 - 0.20)) < 1e-6


def test_plan_warns_on_timeline_gap():
    doc = base_doc()  # has a 5..6s gap between c2 and c3
    segments, warnings = plan_segments(doc, "seq1")
    assert len(segments) == 3
    assert any("gap" in w for w in warnings)


def test_plan_skips_disabled_clips():
    doc = base_doc()
    doc.clip("seq1", "v1", "c2").enabled = False
    segments, _ = plan_segments(doc, "seq1")
    assert len(segments) == 2


def test_plan_rejects_speed_ramp():
    doc = base_doc()
    doc.clip("seq1", "v1", "c1").speed = 2.0
    with pytest.raises(MediaError, match="speed"):
        plan_segments(doc, "seq1")


def test_plan_rejects_nested_sequence_source():
    doc = base_doc()
    doc.clip("seq1", "v1", "c1").source = {"type": "sequence", "ref": "seq1"}
    with pytest.raises(MediaError, match="asset clips"):
        plan_segments(doc, "seq1")


def test_filter_script_shape():
    segments = [Segment("a.mp4", 0.0, 1.5), Segment("b.mp4", 2.0, 3.0)]
    script = build_filter_script(segments, {"a.mp4": 0, "b.mp4": 1},
                                 use_video=True, use_audio=True)
    assert "[0:v]trim=start=0.0:end=1.5,setpts=PTS-STARTPTS[v0];" in script
    assert "[1:a]atrim=start=2.0:end=3.0,asetpts=PTS-STARTPTS[a1];" in script
    assert script.endswith("[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]")


def test_resolve_media_anchors_relative_paths(tmp_path):
    # relative asset paths (pipeline-imported docs) anchor to base_dir,
    # not the process CWD
    anchored = _resolve_media("clips/scene_01.mp4", tmp_path)
    assert anchored == (tmp_path / "clips" / "scene_01.mp4").resolve()
    # absolute paths pass through regardless of base_dir
    abs_path = tmp_path / "talk.mp4"
    assert _resolve_media(str(abs_path), tmp_path) == abs_path.resolve()
    assert _resolve_media(str(abs_path), None) == abs_path.resolve()


def test_filter_script_audio_only():
    script = build_filter_script([Segment("a.m4a", 0.0, 1.0)], {"a.m4a": 0},
                                 use_video=False, use_audio=True)
    assert "trim=start" not in script.replace("atrim=start", "")
    assert script.endswith("[a0]concat=n=1:v=0:a=1[a]")
