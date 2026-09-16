
from videoforge.ai import analyze
from videoforge.ai.changeset import build_changeset
from videoforge.ai.memory import StyleMemory
from videoforge.core.importer import from_pipeline_project
from videoforge.core.transcript import remove_fillers
from videoforge.project import Brief, Project, Scene, WordTiming


def messy_doc():
    """Lead dead air (first word at 1.8s), fillers, a long pause, trailing air."""
    return from_pipeline_project(Project(
        brief=Brief(topic="messy"),
        scenes=[
            Scene(id=1, title="One", narration="Um hello everyone.",
                  video_path="c1.mp4", duration=6.0,
                  words=[WordTiming("Um", 1.80, 2.00),
                         WordTiming("hello", 2.05, 2.45),
                         WordTiming("everyone.", 2.50, 3.00)]),
            Scene(id=2, title="Two", narration="Uh the point is clear.",
                  video_path="c2.mp4", duration=6.0,
                  words=[WordTiming("Uh", 2.00, 2.20),   # ~2s pause before this
                         WordTiming("the", 2.25, 2.40),
                         WordTiming("point", 2.45, 2.80),
                         WordTiming("is", 2.85, 3.00),
                         WordTiming("clear.", 3.05, 3.40)]),  # then trailing air
        ],
    ))


def test_analyze_finds_multiple_issues():
    doc = messy_doc()
    changes = analyze(doc, doc.root_sequence_id)
    detectors = {c.source.get("detector") for c in changes}
    assert "fillers" in detectors
    assert "silences" in detectors
    assert "lead_dead_air" in detectors
    assert "trail_dead_air" in detectors


def test_analyze_changesets_are_previewable_and_ranked():
    doc = messy_doc()
    changes = analyze(doc, doc.root_sequence_id)
    for c in changes:
        assert "effects" in c.preview
        assert c.preview["after"]["duration_s"] <= c.preview["before"]["duration_s"]
    # ranked by time saved, descending
    saved = [c.preview["before"]["duration_s"] - c.preview["after"]["duration_s"]
             for c in changes]
    assert saved == sorted(saved, reverse=True)


def test_analyze_clean_doc_returns_nothing():
    doc = from_pipeline_project(Project(
        brief=Brief(topic="clean"),
        scenes=[Scene(id=1, title="a", narration="Hello there friend.",
                      video_path="c.mp4", duration=1.3,
                      words=[WordTiming("Hello", 0.10, 0.45),
                             WordTiming("there", 0.50, 0.85),
                             WordTiming("friend.", 0.90, 1.20)])]))
    assert analyze(doc, doc.root_sequence_id) == []


def test_analyze_applies_cleanly_through_kernel():
    doc = messy_doc()
    changes = analyze(doc, doc.root_sequence_id)
    top = changes[0]
    before = doc.sequences[doc.root_sequence_id].duration()
    top.op.apply(doc)  # a suggestion op applies without error
    assert doc.sequences[doc.root_sequence_id].duration() < before


def test_style_memory_records_and_hints(tmp_path):
    doc = messy_doc()
    sid = doc.root_sequence_id
    op, _ = remove_fillers(doc, sid)
    cs = build_changeset(doc, sid, op, "suggestion", "Remove fillers",
                         source={"detector": "fillers"})

    mem = StyleMemory(tmp_path / "style.jsonl")
    for _ in range(4):
        mem.record(cs, accepted=True)
    mem.record(cs, accepted=False)

    summary = mem.summary()
    assert summary["total"] == 5
    assert summary["by_source"]["fillers"] == {"accepted": 4, "rejected": 1}
    assert "accepts 'fillers'" in mem.style_hint()  # 4/5 = 0.8 → flagged


def test_style_hint_flags_strong_preferences(tmp_path):
    doc = messy_doc()
    sid = doc.root_sequence_id
    op, _ = remove_fillers(doc, sid)
    cs = build_changeset(doc, sid, op, "suggestion", "t",
                         source={"detector": "silences"})
    mem = StyleMemory(tmp_path / "s.jsonl")
    for _ in range(5):
        mem.record(cs, accepted=False)
    assert "rejects 'silences'" in mem.style_hint()
