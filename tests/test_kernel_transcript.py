from kernel_helpers import sans_rev
from videoforge.core import EditSession
from videoforge.core.importer import from_pipeline_project
from videoforge.core.timebase import s_to_ticks, ticks_to_s
from videoforge.core.transcript import (build_transcript, filler_words,
                                        remove_fillers, silence_spans,
                                        tighten_silences)
from videoforge.project import Brief, Project, Scene, WordTiming

S = s_to_ticks


def pipeline_project():
    return Project(
        brief=Brief(topic="Kernel import test"),
        scenes=[
            Scene(id=1, title="One", narration="Hello um world.",
                  video_path="clips/scene_01.mp4", duration=1.65,
                  words=[WordTiming("Hello", 0.10, 0.50),
                         WordTiming("um", 0.60, 0.80),
                         WordTiming("world.", 0.90, 1.30)]),
            Scene(id=2, title="Two", narration="Second scene here.",
                  video_path="clips/scene_02.mp4", duration=2.00,
                  words=[WordTiming("Second", 0.05, 0.45),
                         WordTiming("scene", 0.50, 0.90),
                         WordTiming("here.", 1.00, 1.55)]),
        ],
    )


def test_import_structure():
    doc = from_pipeline_project(pipeline_project())
    seq = doc.sequences[doc.root_sequence_id]
    kinds = [t.kind for t in seq.tracks]
    assert kinds == ["video", "audio"]
    assert [len(t.clips) for t in seq.tracks] == [2, 2]
    assert seq.duration() == S(1.65) + S(2.00)
    assert len(doc.assets) == 2


def test_transcript_projects_words_onto_timeline():
    doc = from_pipeline_project(pipeline_project())
    words = build_transcript(doc, doc.root_sequence_id)
    assert [w.text for w in words] == ["Hello", "um", "world.",
                                       "Second", "scene", "here."]
    # scene 2 words are offset by scene 1's duration
    assert words[3].start == S(1.65) + S(0.05)
    assert all(b.start >= a.start for a, b in zip(words, words[1:]))


def test_remove_fillers_cuts_exact_span_and_undoes():
    doc = from_pipeline_project(pipeline_project())
    seq_id = doc.root_sequence_id
    session = EditSession(doc)
    before = sans_rev(doc.to_dict())
    dur_before = doc.sequences[seq_id].duration()

    op, n = remove_fillers(doc, seq_id)
    assert n == 1
    session.dispatch(op)

    assert doc.sequences[seq_id].duration() == dur_before - (S(0.80) - S(0.60))
    words_after = [w.text for w in build_transcript(doc, seq_id)]
    assert "um" not in words_after
    assert "Hello" in words_after and "world." in words_after
    # both tracks stayed aligned (video rippled with audio)
    seq = doc.sequences[seq_id]
    assert seq.tracks[0].clips[-1].end == seq.tracks[1].clips[-1].end

    session.undo()
    assert sans_rev(doc.to_dict()) == before


def test_silence_detection_and_tightening():
    doc = from_pipeline_project(pipeline_project())
    seq_id = doc.root_sequence_id
    words = build_transcript(doc, seq_id)
    # gap between "world." (ends 1.30) and "Second" (starts 1.70) = 0.40s
    spans = silence_spans(words, min_gap_s=0.30, keep_s=0.10)
    assert len(spans) == 1
    s, e = spans[0]
    assert abs(ticks_to_s(e - s) - 0.20) < 0.01  # 0.40 gap minus 2x0.10 keep

    dur_before = doc.sequences[seq_id].duration()
    op, n = tighten_silences(doc, seq_id, min_gap_s=0.30, keep_s=0.10)
    assert n == 1
    EditSession(doc).dispatch(op)
    assert doc.sequences[seq_id].duration() == dur_before - (e - s)


def test_no_fillers_returns_none():
    doc = from_pipeline_project(pipeline_project())
    words = build_transcript(doc, doc.root_sequence_id)
    assert len(filler_words(words, fillers={"zzz"})) == 0
    op, n = remove_fillers(doc, doc.root_sequence_id, fillers={"zzz"})
    assert op is None and n == 0
