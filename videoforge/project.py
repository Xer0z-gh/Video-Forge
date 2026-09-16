"""Project data model. `project.json` is the single source of truth for a
video project; every pipeline stage loads it, mutates it, and saves it."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

SCHEMA_VERSION = 1
PROJECT_FILE = "project.json"


@dataclass
class Brief:
    topic: str
    goal: str = "educate"
    audience: str = "general viewers"
    target_minutes: float = 5.0
    writing_style: str = "clear, conversational, curiosity-driven; ~8th grade reading level"
    voice: str = "male-narrator"
    video_style: str = "dark-editorial"


@dataclass
class WordTiming:
    word: str
    start: float  # seconds, scene-relative
    end: float


@dataclass
class ScriptMeta:
    title_options: list[str] = field(default_factory=list)
    hook: str = ""
    description: str = ""
    tags: list[str] = field(default_factory=list)
    thumbnail_text: str = ""


@dataclass
class Scene:
    id: int
    title: str
    narration: str
    visual: str = ""
    audio_path: str | None = None   # all paths relative to the project dir
    image_path: str | None = None
    video_path: str | None = None
    duration: float | None = None   # seconds; measured from rendered media
    words: list[WordTiming] = field(default_factory=list)


@dataclass
class Project:
    brief: Brief
    script_meta: ScriptMeta = field(default_factory=ScriptMeta)
    scenes: list[Scene] = field(default_factory=list)
    stages: dict[str, str] = field(default_factory=dict)  # stage -> done|stale
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "brief": asdict(self.brief),
            "script_meta": asdict(self.script_meta),
            "scenes": [asdict(s) for s in self.scenes],
            "stages": self.stages,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        scenes = []
        for s in d.get("scenes", []):
            words = [WordTiming(**w) for w in s.get("words", [])]
            scenes.append(Scene(**{**s, "words": words}))
        return cls(
            brief=Brief(**d["brief"]),
            script_meta=ScriptMeta(**d.get("script_meta", {})),
            scenes=scenes,
            stages=dict(d.get("stages", {})),
            schema_version=d.get("schema_version", SCHEMA_VERSION),
        )

    def save(self, project_dir: Path) -> None:
        path = Path(project_dir) / PROJECT_FILE
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        tmp.replace(path)  # atomic on the same filesystem — crash-safe saves

    @classmethod
    def load(cls, project_dir: Path) -> "Project":
        path = Path(project_dir) / PROJECT_FILE
        if not path.exists():
            raise FileNotFoundError(
                f"no {PROJECT_FILE} in {project_dir} — run `videoforge new` first")
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
