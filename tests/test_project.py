import pytest

from videoforge.project import Brief, Project, Scene, ScriptMeta, WordTiming


def test_roundtrip(tmp_path):
    p = Project(
        brief=Brief(topic="Test topic", target_minutes=1.0),
        script_meta=ScriptMeta(title_options=["T1", "T2"], hook="A hook.",
                               description="Desc.", tags=["a", "b"],
                               thumbnail_text="BIG WORDS"),
        scenes=[Scene(id=1, title="Hook", narration="Hello world.",
                      visual="montage", audio_path="audio/scene_01.mp3",
                      image_path="images/scene_01.png", duration=1.25,
                      words=[WordTiming("Hello", 0.0, 0.4),
                             WordTiming("world.", 0.4, 0.9)])],
        stages={"script": "done", "voice": "stale"},
    )
    p.save(tmp_path)
    q = Project.load(tmp_path)
    assert q.brief == p.brief
    assert q.script_meta == p.script_meta
    assert q.scenes == p.scenes
    assert q.stages == {"script": "done", "voice": "stale"}
    assert q.schema_version == 1


def test_load_missing_project(tmp_path):
    with pytest.raises(FileNotFoundError):
        Project.load(tmp_path)


def test_save_is_reloadable_after_partial_mutation(tmp_path):
    p = Project(brief=Brief(topic="t"))
    p.save(tmp_path)
    p.scenes.append(Scene(id=1, title="A", narration="B"))
    p.stages["script"] = "done"
    p.save(tmp_path)
    q = Project.load(tmp_path)
    assert len(q.scenes) == 1
    assert q.stages["script"] == "done"
