"""Preview assets for the shell timeline: audio peak envelopes and video
thumbnail strips. Generated once per asset, cached under
<project>/kernel/previews/<asset_id>/, served by the shell."""

from __future__ import annotations

import json
import subprocess
from array import array
from pathlib import Path

from .core.model import Document
from .core.timebase import ticks_to_s
from .media import MediaError, probe, run_ffmpeg

PEAKS_PER_SECOND = 25
PCM_RATE = 8000
THUMB_WIDTH = 160
MAX_THUMBS = 60


def peaks_from_pcm(data: bytes, rate: int = PCM_RATE,
                   per_second: int = PEAKS_PER_SECOND) -> list[int]:
    """Mono s16le PCM -> peak envelope, one 0-100 value per bucket."""
    if not data:
        return []
    samples = array("h")
    samples.frombytes(data[: len(data) // 2 * 2])
    if not samples:
        return []
    per_bucket = max(rate // per_second, 1)
    peaks = []
    for i in range(0, len(samples), per_bucket):
        bucket = samples[i:i + per_bucket]
        peak = max(abs(s) for s in bucket)
        peaks.append(min(100, round(peak / 327.67)))
    return peaks


def audio_peaks(ffmpeg: str, media_path: Path,
                per_second: int = PEAKS_PER_SECOND) -> list[int]:
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(media_path), "-map", "a:0",
         "-ac", "1", "-ar", str(PCM_RATE), "-f", "s16le", "-"],
        capture_output=True, timeout=600)
    if proc.returncode != 0:
        return []
    return peaks_from_pcm(proc.stdout, PCM_RATE, per_second)


def thumbnail_strip(ffmpeg: str, media_path: Path, out_dir: Path,
                    duration_s: float) -> tuple[int, float]:
    """Write t0001.jpg... into out_dir; returns (count, interval_s)."""
    interval = max(1.0, duration_s / MAX_THUMBS)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(ffmpeg, ["-i", str(media_path),
                        "-vf", f"fps=1/{interval:.3f},scale={THUMB_WIDTH}:-2",
                        "-q:v", "5", str(out_dir / "t%04d.jpg")])
    return len(list(out_dir.glob("t*.jpg"))), interval


def ensure_previews(doc: Document, previews_dir: Path, ffmpeg: str,
                    ffprobe: str, base_dir: Path | None = None,
                    log=print) -> dict:
    """Generate any missing previews; return the manifest
    {asset_id: {peaks_per_second, peaks_count, thumbs, interval_s}}."""
    previews_dir = Path(previews_dir)
    manifest: dict[str, dict] = {}
    for asset in doc.assets.values():
        if not asset.path or asset.duration <= 0:
            continue
        src = Path(asset.path)
        if not src.is_absolute() and base_dir is not None:
            src = Path(base_dir) / src
        if not src.exists():
            continue
        adir = previews_dir / asset.id
        meta_path = adir / "meta.json"
        if meta_path.exists():
            manifest[asset.id] = json.loads(meta_path.read_text(encoding="utf-8"))
            continue
        try:
            kinds = {s["codec_type"] for s in probe(ffprobe, src)["streams"]}
        except MediaError:
            continue
        meta = {"peaks_per_second": PEAKS_PER_SECOND, "peaks_count": 0,
                "thumbs": 0, "interval_s": 0.0}
        adir.mkdir(parents=True, exist_ok=True)
        if "audio" in kinds:
            peaks = audio_peaks(ffmpeg, src)
            if peaks:
                (adir / "peaks.json").write_text(json.dumps(peaks),
                                                 encoding="utf-8")
                meta["peaks_count"] = len(peaks)
        if "video" in kinds:
            try:
                count, interval = thumbnail_strip(
                    ffmpeg, src, adir, ticks_to_s(asset.duration))
                meta["thumbs"] = count
                meta["interval_s"] = round(interval, 3)
            except MediaError as e:
                log(f"previews: thumbnails failed for {asset.id}: {e}")
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        manifest[asset.id] = meta
        log(f"previews: {asset.id} -> {meta['peaks_count']} peaks, "
            f"{meta['thumbs']} thumbs")
    return manifest
