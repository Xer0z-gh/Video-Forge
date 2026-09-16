"""Bridge from the S0 generation pipeline into the kernel: a pipeline
project becomes a kernel Document (one sequence, linked video/audio clips
per scene, word timings preserved in asset metadata for the transcript
surface)."""

from __future__ import annotations

from dataclasses import asdict

from ..project import Project
from .model import Asset, Clip, Document, Sequence, SequenceFormat, Track, new_id
from .timebase import s_to_ticks
from .transcript import TAIL_GAP_S, estimate_word_dicts


def from_pipeline_project(project: Project, name: str | None = None) -> Document:
    doc = Document(name=name or project.brief.topic)
    video_track = Track(id=new_id(), kind="video", name="V1")
    audio_track = Track(id=new_id(), kind="audio", name="A1")
    seq = Sequence(id=new_id(), name="Main",
                   format=SequenceFormat(1920, 1080, 30, 1, 48000),
                   tracks=[video_track, audio_track])
    doc.sequences[seq.id] = seq
    doc.root_sequence_id = seq.id

    t = 0
    for scene in project.scenes:
        if not scene.duration or scene.duration <= 0:
            raise ValueError(f"scene {scene.id} has no measured duration — "
                             "run the pipeline through the 'scenes' stage first")
        dur = s_to_ticks(scene.duration)
        # engines without word boundaries (SAPI) get estimated timings so the
        # transcript surface and captions still work
        words = ([asdict(w) for w in scene.words] if scene.words
                 else estimate_word_dicts(scene.narration,
                                          scene.duration - TAIL_GAP_S))
        asset = Asset(id=new_id(), kind="video", path=scene.video_path or "",
                      duration=dur,
                      meta={"words": words,
                            "narration": scene.narration,
                            "scene_title": scene.title})
        doc.assets[asset.id] = asset
        link = new_id()  # this scene's video + audio move/trim/split as one
        for track in (video_track, audio_track):
            track.clips.append(Clip(id=new_id(),
                                    source={"type": "asset", "ref": asset.id},
                                    start=t, duration=dur, name=scene.title,
                                    link_group=link))
        t += dur
    return doc
