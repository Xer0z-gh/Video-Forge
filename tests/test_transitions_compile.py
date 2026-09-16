"""S3 finishing internals: the keyframe -> filtergraph compiler, transition
planning/clamping, the mixed xfade/concat graph, and caption time-shift."""

import pytest

from kernel_helpers import base_doc, sans_rev
from videoforge.core import EditSession
from videoforge.core.edits import set_transitions
from videoforge.core.importer import from_pipeline_project
from videoforge.core.model import Keyframe, Property
from videoforge.core.timebase import s_to_ticks, ticks_to_s
from videoforge.export import (Transition, build_filter_script, piecewise_expr,
                               plan_segments, plan_transitions, shift_ticks,
                               write_captions)
from videoforge.media import MediaError
from videoforge.project import Brief, Project, Scene, WordTiming

S = s_to_ticks


# ------------------------------------------------------ expression compiler

def test_piecewise_expr_linear():
    pts = [(0.0, 0.0, "linear"), (2.0, 1.0, "hold")]
    assert piecewise_expr(pts) == "if(lt(t,2),(0+(1)*(t-0)/2),1)"


def test_piecewise_expr_hold_is_constant():
    pts = [(0.0, 0.5, "hold"), (2.0, 1.0, "linear")]
    assert piecewise_expr(pts) == "if(lt(t,2),0.5,1)"


def test_piecewise_expr_single_point():
    assert piecewise_expr([(0.0, 0.3, "linear")]) == "0.3"


def test_volume_keyframes_compile_to_frame_expression():
    doc = base_doc()
    clip = doc.clip("seq1", "v1", "c1")
    clip.properties["volume"] = Property(
        keyframes=[Keyframe(0, 0.0), Keyframe(S(1), 1.0)])
    segments, warnings = plan_segments(doc, "seq1")
    assert not [w for w in warnings if "volume" in w]  # (base_doc has a gap)
    (flt,) = segments[0].audio_filters
    assert flt.startswith("volume=volume='if(lt(t,1),(0+(1)*(t-0)/1)")
    assert flt.endswith("':eval=frame")
    assert segments[1].audio_filters == ()  # untouched clips stay clean


def test_static_volume_compiles_to_constant():
    doc = base_doc()
    doc.clip("seq1", "v1", "c1").properties["volume"] = Property(value=0.5)
    segments, _ = plan_segments(doc, "seq1")
    assert segments[0].audio_filters == ("volume=0.5",)


def test_opacity_edge_ramps_compile_to_fades():
    doc = base_doc()
    doc.clip("seq1", "v1", "c1").properties["opacity"] = Property(keyframes=[
        Keyframe(0, 0.0), Keyframe(S(0.5), 1.0),
        Keyframe(S(1.5), 1.0), Keyframe(S(2), 0.0)])
    segments, warnings = plan_segments(doc, "seq1")
    assert segments[0].video_filters == (
        "fade=t=in:st=0:d=0.500", "fade=t=out:st=1.500:d=0.500")
    assert not [w for w in warnings if "opacity" in w]  # (base_doc has a gap)


def test_mid_clip_opacity_dip_is_reported_not_compiled():
    doc = base_doc()
    doc.clip("seq1", "v1", "c1").properties["opacity"] = Property(keyframes=[
        Keyframe(0, 1.0), Keyframe(S(1), 0.3), Keyframe(S(2), 1.0)])
    segments, warnings = plan_segments(doc, "seq1")
    assert segments[0].video_filters == ()
    assert any("compositor" in w for w in warnings)


# --------------------------------------------------- transitions & planning

def test_set_transitions_builder_and_undo():
    doc = base_doc()
    session = EditSession(doc)
    before = sans_rev(doc.to_dict())
    op = set_transitions(doc, "seq1", kind="fade", duration_s=0.5)
    assert len(op) == 2  # 3 clips -> 2 boundaries
    session.dispatch(op)
    assert "transition" in doc.clip("seq1", "v1", "c1").properties
    assert "transition" not in doc.clip("seq1", "v1", "c3").properties
    session.undo()
    assert sans_rev(doc.to_dict()) == before


def test_plan_transitions_positions_and_kind():
    doc = base_doc()
    set_transitions(doc, "seq1", kind="dissolve", duration_s=0.5).apply(doc)
    trans = plan_transitions(doc, "seq1")
    assert [(t.after_index, t.at, t.kind) for t in trans] == [
        (0, S(2), "dissolve"), (1, S(5), "dissolve")]
    assert all(abs(t.duration_s - 0.5) < 1e-6 for t in trans)


def test_transition_duration_clamped_to_media():
    doc = base_doc()
    set_transitions(doc, "seq1", duration_s=10.0).apply(doc)
    trans = plan_transitions(doc, "seq1")
    # boundary 0: min(2s, 3s) - 0.05s headroom
    assert abs(trans[0].duration_s - 1.95) < 1e-6


def test_unknown_transition_kind_rejected_at_plan():
    doc = base_doc()
    doc.clip("seq1", "v1", "c1").properties["transition"] = Property(
        value={"kind": "sparkle", "duration_s": 0.5})
    with pytest.raises(MediaError, match="sparkle"):
        plan_transitions(doc, "seq1")


def test_shift_ticks():
    trans = [Transition(0, S(2), S(0.5), "fade")]
    assert shift_ticks(S(1), trans) == S(1)
    assert shift_ticks(S(2), trans) == S(1.5)
    assert shift_ticks(S(3), trans) == S(2.5)


def test_filter_script_mixes_xfade_and_concat():
    doc = base_doc()
    set_transitions(doc, "seq1", duration_s=0.5).apply(doc)
    # keep only the first boundary's transition
    del doc.clip("seq1", "v1", "c2").properties["transition"]
    segments, _ = plan_segments(doc, "seq1")
    trans = plan_transitions(doc, "seq1")
    script = build_filter_script(segments, {"x.mp4": 0}, True, True,
                                 transitions=trans,
                                 normalize=(1920, 1080, "30/1"))
    assert ("[v0][v1]xfade=transition=fade:duration=0.500:offset=1.500[xv1]"
            in script)
    assert "[xv1][v2]concat=n=2:v=1:a=0[xv2]" in script
    assert "[a0][a1]acrossfade=d=0.500[xa1]" in script
    assert "[xa1][a2]concat=n=2:v=0:a=1[xa2]" in script
    assert "aformat=sample_rates=48000" in script      # uniform audio for fades
    assert "scale=1920:1080" in script                 # xfade-compatible video
    assert script.endswith("[xv2]null[v];\n[xa2]anull[a]")


def test_write_captions_compensates_for_transitions(tmp_path):
    project = Project(
        brief=Brief(topic="shift test"),
        scenes=[
            Scene(id=1, title="One", narration="First scene words.",
                  video_path="c1.mp4", duration=1.65,
                  words=[WordTiming("First", 0.10, 0.50),
                         WordTiming("scene", 0.55, 1.00),
                         WordTiming("words.", 1.05, 1.30)]),
            Scene(id=2, title="Two", narration="Second scene starts.",
                  video_path="c2.mp4", duration=2.0,
                  words=[WordTiming("Second", 0.05, 0.45),
                         WordTiming("scene", 0.50, 0.90),
                         WordTiming("starts.", 0.95, 1.40)]),
        ])
    doc = from_pipeline_project(project)
    sid = doc.root_sequence_id

    write_captions(doc, sid, tmp_path, filename="plain.ass")
    set_transitions(doc, sid, duration_s=0.4).apply(doc)
    trans = plan_transitions(doc, sid)
    write_captions(doc, sid, tmp_path, transitions=trans, filename="faded.ass")

    plain = (tmp_path / "plain.ass").read_text(encoding="utf-8")
    faded = (tmp_path / "faded.ass").read_text(encoding="utf-8")
    assert "0:00:01.70" in plain   # scene 2 starts at 1.65 + 0.05
    assert "0:00:01.30" in faded   # ...0.4s earlier under the crossfade
    assert ticks_to_s(trans[0].duration) == pytest.approx(0.4)
