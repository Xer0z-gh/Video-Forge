from videoforge.project import Brief, Project, Scene
from videoforge.stages.package import _fmt_ts, chapters_for


def test_fmt_ts():
    assert _fmt_ts(0) == "0:00"
    assert _fmt_ts(75) == "1:15"
    assert _fmt_ts(3725) == "1:02:05"


def test_chapters_accumulate_measured_durations():
    project = Project(brief=Brief(topic="t"), scenes=[
        Scene(id=1, title="Hook", narration="a", duration=12.5),
        Scene(id=2, title="Middle", narration="b", duration=47.5),
        Scene(id=3, title="End", narration="c", duration=30.0),
    ])
    chapters = chapters_for(project)
    assert chapters == [
        {"time": "0:00", "title": "Hook"},
        {"time": "0:12", "title": "Middle"},
        {"time": "1:00", "title": "End"},
    ]
