"""ffmpeg/ffprobe discovery and subprocess helpers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path


class MediaError(RuntimeError):
    pass


def find_tool(name: str, override: str | None = None) -> str:
    if override:
        return override
    found = shutil.which(name)
    if found:
        return found
    # winget installs land here even when PATH hasn't refreshed
    winget_link = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
    if winget_link.exists():
        return str(winget_link)
    raise MediaError(
        f"{name} not found — install ffmpeg (winget install Gyan.FFmpeg) "
        f"or set {name}_path in videoforge.json")


def run_ffmpeg(ffmpeg: str, args: list[str], cwd: Path | None = None,
               timeout: int = 3600) -> subprocess.CompletedProcess:
    cmd = [ffmpeg, "-hide_banner", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=cwd, timeout=timeout)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.splitlines()[-15:])
        raise MediaError(f"ffmpeg failed ({proc.returncode}):\n{tail}")
    return proc


def probe(ffprobe: str, path: Path | str) -> dict:
    cmd = [ffprobe, "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=120)
    if proc.returncode != 0:
        raise MediaError(f"ffprobe failed on {path}: {proc.stderr[-300:]}")
    return json.loads(proc.stdout)


def duration_of(ffprobe: str, path: Path | str) -> float:
    return float(probe(ffprobe, path)["format"]["duration"])
