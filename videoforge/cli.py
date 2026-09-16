"""Command-line entry point: videoforge new | build | status."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import pipeline
from .config import write_default_config
from .project import Brief, Project

DEFAULT_STYLE = "clear, conversational, curiosity-driven; ~8th grade reading level"


def cmd_new(args) -> None:
    project_dir = Path(args.dir)
    if (project_dir / "project.json").exists():
        sys.exit(f"error: {project_dir} already contains a project")
    project_dir.mkdir(parents=True, exist_ok=True)
    brief = Brief(topic=args.topic, goal=args.goal, audience=args.audience,
                  target_minutes=args.minutes, writing_style=args.writing_style,
                  voice=args.voice, video_style=args.video_style)
    Project(brief=brief).save(project_dir)
    write_default_config(project_dir)
    print(f"created {project_dir / 'project.json'}")
    print("edit videoforge.json to change providers/voice, then run:")
    print(f"  videoforge build {project_dir}")


def cmd_build(args) -> None:
    project = pipeline.run(Path(args.dir), stage=args.stage, upto=args.upto,
                           force=args.force)
    if project.stages.get("package") == "done":
        print(f"\nDone. Upload-ready artifacts in {Path(args.dir) / 'out'}")


def cmd_status(args) -> None:
    project = Project.load(Path(args.dir))
    print(f"topic:  {project.brief.topic}")
    print(f"target: {project.brief.target_minutes} min | scenes: {len(project.scenes)}")
    for name in pipeline.STAGE_NAMES:
        print(f"  {name:9s} {project.stages.get(name, '-')}")


def main(argv=None) -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    p = argparse.ArgumentParser(
        prog="videoforge",
        description="AI YouTube production pipeline: brief -> rendered, "
                    "captioned, upload-ready video")
    sub = p.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new", help="create a project from a brief")
    n.add_argument("dir", help="project directory to create")
    n.add_argument("--topic", required=True)
    n.add_argument("--goal", default="educate")
    n.add_argument("--audience", default="general viewers")
    n.add_argument("--minutes", type=float, default=5.0, help="target length")
    n.add_argument("--writing-style", default=DEFAULT_STYLE)
    n.add_argument("--voice", default="male-narrator",
                   help="style key (male-narrator, female-warm, ...) or a raw "
                        "edge voice id like en-US-AndrewNeural")
    n.add_argument("--video-style", default="dark-editorial")
    n.set_defaults(fn=cmd_new)

    b = sub.add_parser("build", help="run the pipeline (resumes where it left off)")
    b.add_argument("dir")
    b.add_argument("--stage", choices=pipeline.STAGE_NAMES,
                   help="re-run a single stage (downstream stages go stale)")
    b.add_argument("--upto", choices=pipeline.STAGE_NAMES,
                   help="stop after this stage")
    b.add_argument("--force", action="store_true", help="re-run completed stages")
    b.set_defaults(fn=cmd_build)

    s = sub.add_parser("status", help="show stage progress")
    s.add_argument("dir")
    s.set_defaults(fn=cmd_status)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
