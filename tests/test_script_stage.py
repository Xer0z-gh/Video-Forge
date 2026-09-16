import json
from types import SimpleNamespace

import pytest

from videoforge.project import Brief, Project
from videoforge.providers.llm import FixtureProvider
from videoforge.stages import script

SCRIPT_JSON = json.dumps({
    "title_options": ["Great Title", "Alt Title"],
    "hook": "What if everything you knew was wrong?",
    "description": "A video about testing things properly.",
    "tags": ["test", "video"],
    "thumbnail_text": "BIG TEST",
    "scenes": [
        {"title": "The Hook", "narration": "GIF files are everywhere.",
         "visual": "fast montage"},
        {"title": "The End", "narration": "Subscribe for more.",
         "visual": "logo card"},
    ],
})


def make_ctx(llm, pron=None):
    return SimpleNamespace(llm=llm, config={"pronunciation": pron or {}},
                           log=lambda msg: None)


def test_script_stage_populates_project():
    project = Project(brief=Brief(topic="t", target_minutes=0.5))
    script.run(project, make_ctx(FixtureProvider([SCRIPT_JSON])))
    assert [s.id for s in project.scenes] == [1, 2]
    assert project.scenes[0].title == "The Hook"
    assert project.script_meta.title_options[0] == "Great Title"
    assert project.script_meta.thumbnail_text == "BIG TEST"
    assert project.script_meta.tags == ["test", "video"]


def test_script_stage_applies_pronunciation_fixes():
    project = Project(brief=Brief(topic="t"))
    script.run(project, make_ctx(FixtureProvider([SCRIPT_JSON]),
                                 pron={"GIF": "jif"}))
    assert "jif files" in project.scenes[0].narration


def test_script_stage_rejects_single_scene():
    bad = json.dumps({"scenes": [{"title": "x", "narration": "y"}]})
    project = Project(brief=Brief(topic="t"))
    with pytest.raises(ValueError):
        script.run(project, make_ctx(FixtureProvider([bad])))


def test_script_stage_rejects_empty_narration():
    bad = json.dumps({"scenes": [{"title": "a", "narration": "ok"},
                                 {"title": "b", "narration": "   "}]})
    project = Project(brief=Brief(topic="t"))
    with pytest.raises(ValueError):
        script.run(project, make_ctx(FixtureProvider([bad])))
