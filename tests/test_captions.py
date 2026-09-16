"""Core word estimation + the unified S0 caption stage (kernel-backed)."""

from types import SimpleNamespace

from videoforge.core.transcript import estimate_word_dicts
from videoforge.project import Brief, Project, Scene, WordTiming
from videoforge.stages import captions


def test_estimate_word_dicts_spans_duration():
    words = estimate_word_dicts("one two three four five", 10.0)
    assert len(words) == 5
    assert words[0]["start"] >= 0
    assert abs(words[-1]["end"] - 10.0) < 0.05
    for a, b in zip(words, words[1:]):
        assert b["start"] >= a["start"]


def test_estimate_word_dicts_empty_and_zero():
    assert estimate_word_dicts("", 5.0) == []
    assert estimate_word_dicts("hello", 0.0) == []


def _project():
    return Project(
        brief=Brief(topic="caption stage test"),
        scenes=[
            Scene(id=1, title="One", narration="Hello wonderful world.",
                  video_path="clips/scene_01.mp4", duration=1.65,
                  words=[WordTiming("Hello", 0.10, 0.50),
                         WordTiming("wonderful", 0.55, 1.00),
                         WordTiming("world.", 1.05, 1.30)]),
            # no word timings (SAPI path) — the importer must estimate
            Scene(id=2, title="Two", narration="Estimated words appear here.",
                  video_path="clips/scene_02.mp4", duration=2.0, words=[]),
        ],
    )


def _ctx(project_dir, config=None):
    project_dir.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(project_dir=project_dir, config=config or {},
                           log=lambda msg: None)


def test_caption_stage_writes_sidecars_including_estimated_words(tmp_path):
    captions.run(_project(), _ctx(tmp_path))
    srt = (tmp_path / "out" / "captions.srt").read_text(encoding="utf-8")
    ass = (tmp_path / "out" / "captions.ass").read_text(encoding="utf-8")
    assert "Hello wonderful world." in srt
    assert "Estimated" in srt          # wordless scene got estimated timings
    assert "PlayResX: 1920" in ass
    assert "Dialogue:" in ass


def test_caption_stage_compensates_for_scene_crossfades(tmp_path):
    plain = _ctx(tmp_path / "plain")
    faded = _ctx(tmp_path / "faded",
                 config={"scene_transition": {"kind": "fade", "duration_s": 0.4}})
    captions.run(_project(), plain)
    captions.run(_project(), faded)
    srt_plain = (plain.project_dir / "out" / "captions.srt").read_text("utf-8")
    srt_faded = (faded.project_dir / "out" / "captions.srt").read_text("utf-8")
    # scene 2's words start 0.4s earlier when the boundary crossfades
    assert "00:00:01,700" in srt_plain   # scene1 dur 1.65 + first word 0.05
    assert "00:00:01,300" in srt_faded
