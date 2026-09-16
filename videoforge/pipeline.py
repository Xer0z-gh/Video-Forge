"""Stage runner: ordered stages with per-stage checkpointing, resume, and
downstream invalidation. A crash mid-build resumes at the failed stage."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import load_config, make_llm, make_tts
from .media import find_tool
from .project import Project
from .stages import assemble, captions, package, scenes, script, visuals, voice

STAGES: list[tuple[str, Callable]] = [
    ("script", script.run),
    ("voice", voice.run),
    ("visuals", visuals.run),
    ("scenes", scenes.run),
    ("captions", captions.run),
    ("assemble", assemble.run),
    ("package", package.run),
]
STAGE_NAMES = [n for n, _ in STAGES]


@dataclass
class Context:
    project_dir: Path
    config: dict
    llm: object = None
    tts: object = None
    ffmpeg: str = ""
    ffprobe: str = ""
    _log_file: object = field(default=None, repr=False)

    def log(self, msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        if self._log_file:
            self._log_file.write(line + "\n")
            self._log_file.flush()


def run(project_dir: Path, stage: str | None = None, upto: str | None = None,
        force: bool = False) -> Project:
    project_dir = Path(project_dir).resolve()
    project = Project.load(project_dir)
    config = load_config(project_dir)

    if stage:
        if stage not in STAGE_NAMES:
            raise ValueError(f"unknown stage {stage!r}; choose from {STAGE_NAMES}")
        selected = [(n, f) for n, f in STAGES if n == stage]
    else:
        selected = STAGES
        if upto:
            if upto not in STAGE_NAMES:
                raise ValueError(f"unknown stage {upto!r}; choose from {STAGE_NAMES}")
            selected = STAGES[: STAGE_NAMES.index(upto) + 1]

    will_run = {n for n, _ in selected
                if force or stage or project.stages.get(n) != "done"}

    ctx = Context(project_dir=project_dir, config=config)
    ctx.ffmpeg = find_tool("ffmpeg", config.get("ffmpeg_path"))
    ctx.ffprobe = find_tool("ffprobe", config.get("ffprobe_path"))
    if "script" in will_run:
        ctx.llm = make_llm(config)
    if "voice" in will_run:
        ctx.tts = make_tts(config, project.brief)

    with open(project_dir / "build.log", "a", encoding="utf-8") as log_file:
        ctx._log_file = log_file
        for name, fn in selected:
            if name not in will_run:
                ctx.log(f"{name}: already done (skipping; --force to redo)")
                continue
            t0 = time.time()
            ctx.log(f"--- {name} ---")
            fn(project, ctx)
            project.stages[name] = "done"
            # anything downstream of a re-run stage is now stale
            for later in STAGE_NAMES[STAGE_NAMES.index(name) + 1:]:
                if project.stages.get(later) == "done":
                    project.stages[later] = "stale"
            project.save(project_dir)
            ctx.log(f"--- {name} done in {time.time() - t0:.1f}s ---")
    return project
