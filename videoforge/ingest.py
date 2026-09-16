"""Media ingest: external footage -> kernel project.

Probes streams, builds a Document (video/audio clips over one asset),
transcribes speech to word timings, and detects silences and scene
changes — everything the transcript editor needs, stored on the asset."""

from __future__ import annotations

import re
from pathlib import Path

from .core import EditSession
from .core.model import Asset, Clip, Document, Sequence, SequenceFormat, Track, new_id
from .core.timebase import s_to_ticks
from .media import MediaError, find_tool, probe, run_ffmpeg

_SILENCE_START = re.compile(r"silence_start:\s*([\d.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*([\d.]+)")
_SCENE_PTS = re.compile(r"pts_time:([\d.]+)")


def parse_silences(stderr: str) -> list[list[float]]:
    """ffmpeg silencedetect output -> [start_s, end_s] spans."""
    spans, start = [], None
    for line in stderr.splitlines():
        m = _SILENCE_START.search(line)
        if m:
            start = float(m.group(1))
            continue
        m = _SILENCE_END.search(line)
        if m and start is not None:
            spans.append([start, float(m.group(1))])
            start = None
    return spans


def parse_scene_times(stderr: str) -> list[float]:
    """showinfo output (after a scene-change select filter) -> timestamps."""
    return [float(m.group(1)) for line in stderr.splitlines()
            if "Parsed_showinfo" in line and (m := _SCENE_PTS.search(line))]


def detect_silences(ffmpeg: str, path: Path, noise_db: int = -35,
                    min_s: float = 0.4) -> list[list[float]]:
    proc = run_ffmpeg(ffmpeg, [
        "-i", str(path), "-af", f"silencedetect=noise={noise_db}dB:d={min_s}",
        "-f", "null", "-"])
    return parse_silences(proc.stderr)


def detect_scene_changes(ffmpeg: str, path: Path,
                         threshold: float = 0.4) -> list[float]:
    proc = run_ffmpeg(ffmpeg, [
        "-i", str(path), "-vf", f"select='gt(scene,{threshold})',showinfo",
        "-f", "null", "-"])
    return parse_scene_times(proc.stderr)


def parse_fps(raw: str | None) -> tuple[int, int]:
    num, _, den = (raw or "30/1").partition("/")
    try:
        return max(int(num), 1), max(int(den or "1"), 1)
    except ValueError:
        return 30, 1


def ingest_media(media_path: Path, project_dir: Path, transcriber=None,
                 ffmpeg: str | None = None, ffprobe: str | None = None,
                 log=print) -> EditSession:
    """Create a forge project (kernel journal) from a media file."""
    media_path = Path(media_path).resolve()
    if not media_path.exists():
        raise FileNotFoundError(media_path)
    ffmpeg = ffmpeg or find_tool("ffmpeg")
    ffprobe = ffprobe or find_tool("ffprobe")

    info = probe(ffprobe, media_path)
    duration_s = float(info["format"]["duration"])
    vstream = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    astream = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    if vstream is None and astream is None:
        raise MediaError(f"{media_path.name}: no audio or video streams")

    dur = s_to_ticks(duration_s)
    asset = Asset(
        id=new_id(), kind="video" if vstream else "audio",
        path=str(media_path), duration=dur,
        meta={"probe": {
            "duration_s": duration_s,
            "width": vstream.get("width") if vstream else None,
            "height": vstream.get("height") if vstream else None,
            "sample_rate": int(astream["sample_rate"]) if astream else None,
        }})

    fps_num, fps_den = parse_fps(vstream.get("r_frame_rate") if vstream else None)
    tracks: list[Track] = []
    if vstream:
        tracks.append(Track(id=new_id(), kind="video", name="V1"))
    if astream:
        tracks.append(Track(id=new_id(), kind="audio", name="A1"))
    for track in tracks:
        track.clips.append(Clip(id=new_id(),
                                source={"type": "asset", "ref": asset.id},
                                start=0, duration=dur, name=media_path.stem))

    seq = Sequence(id=new_id(), name="Main",
                   format=SequenceFormat(
                       width=(vstream.get("width") if vstream else None) or 1920,
                       height=(vstream.get("height") if vstream else None) or 1080,
                       fps_num=fps_num, fps_den=fps_den,
                       sample_rate=int(astream["sample_rate"]) if astream else 48000),
                   tracks=tracks)
    doc = Document(name=media_path.stem)
    doc.assets[asset.id] = asset
    doc.sequences[seq.id] = seq
    doc.root_sequence_id = seq.id

    if transcriber is not None:
        log(f"ingest: transcribing {media_path.name} "
            "(first run downloads the model)...")
        words = transcriber.transcribe(media_path)
        asset.meta["words"] = words
        log(f"ingest: {len(words)} words transcribed")
    if astream:
        try:
            asset.meta["silences"] = detect_silences(ffmpeg, media_path)
            log(f"ingest: {len(asset.meta['silences'])} silent span(s) >= 0.4s")
        except MediaError as e:
            log(f"ingest: silence detection failed ({e}); continuing")
    if vstream:
        try:
            asset.meta["scene_changes"] = detect_scene_changes(ffmpeg, media_path)
            log(f"ingest: {len(asset.meta['scene_changes'])} scene change(s)")
        except MediaError as e:
            log(f"ingest: scene detection failed ({e}); continuing")

    project_dir = Path(project_dir)
    project_dir.mkdir(parents=True, exist_ok=True)
    return EditSession.create(doc, project_dir / "kernel")
