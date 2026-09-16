"""Stage 1: brief -> full script + SEO metadata, as strict JSON from the LLM."""

from __future__ import annotations

from ..project import Project, Scene, ScriptMeta
from ..providers.llm import complete_json

SYSTEM = (
    "You are a senior YouTube scriptwriter. You write tight, retention-optimized "
    "narration for voice-over videos. You respond with ONLY a single JSON object "
    "matching the requested schema — no markdown, no commentary."
)


def _prompt(brief) -> str:
    words = int(brief.target_minutes * 150)
    lo = max(3, round(brief.target_minutes * 1.2))
    hi = max(4, round(brief.target_minutes * 2.5))
    return f"""Write a complete YouTube voice-over script.

TOPIC: {brief.topic}
GOAL: {brief.goal}
AUDIENCE: {brief.audience}
TARGET LENGTH: {brief.target_minutes} minutes (~{words} words of narration total)
WRITING STYLE: {brief.writing_style}

Structure requirements:
- Scene 1 is a HOOK: open a curiosity loop in the first two sentences. No greetings, no "in this video".
- Use open loops, concrete examples, and pattern interrupts between sections.
- Close the loop opened in the hook before the final scene.
- Final scene is a short, natural call to action.
- {lo}-{hi} scenes. Narration must total roughly {words} words.
- Narration is spoken text only: no stage directions, no markdown, no emoji.

Return ONLY this JSON object:
{{
  "title_options": ["5 click-worthy titles, best first"],
  "hook": "the first two sentences of scene 1",
  "description": "150-250 word YouTube description; the first line is the strongest",
  "tags": ["12-18 search tags"],
  "thumbnail_text": "2-4 punchy words for the thumbnail",
  "scenes": [
    {{"title": "3-6 word on-screen heading", "narration": "spoken text", "visual": "one-line visual direction"}}
  ]
}}"""


def run(project: Project, ctx) -> None:
    data = complete_json(ctx.llm, _prompt(project.brief), system=SYSTEM)
    scenes_raw = data.get("scenes") or []
    if len(scenes_raw) < 2:
        raise ValueError(f"script came back with {len(scenes_raw)} scene(s); need at least 2")

    pron: dict = ctx.config.get("pronunciation") or {}
    scenes: list[Scene] = []
    for i, s in enumerate(scenes_raw, start=1):
        narration = (s.get("narration") or "").strip()
        if not narration:
            raise ValueError(f"scene {i} has empty narration")
        for src, repl in pron.items():
            narration = narration.replace(src, repl)
        scenes.append(Scene(
            id=i,
            title=(s.get("title") or f"Part {i}").strip(),
            narration=narration,
            visual=(s.get("visual") or "").strip(),
        ))

    project.scenes = scenes
    project.script_meta = ScriptMeta(
        title_options=[str(t) for t in (data.get("title_options") or [])][:5]
                      or [project.brief.topic],
        hook=str(data.get("hook") or ""),
        description=str(data.get("description") or ""),
        tags=[str(t) for t in (data.get("tags") or [])][:20],
        thumbnail_text=str(data.get("thumbnail_text") or "")[:40],
    )
    total_words = sum(len(s.narration.split()) for s in scenes)
    ctx.log(f"script: {len(scenes)} scenes, {total_words} words "
            f"(~{total_words / 150:.1f} min at 150 wpm)")
