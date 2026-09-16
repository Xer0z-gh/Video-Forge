"""Rational time. All kernel times are integer ticks at 705,600,000/s (the
"flick"), which divides evenly by 24/25/30/48/50/60/90/100/120 fps and
44.1/48 kHz — float-seconds drift can never corrupt sync on long timelines."""

from __future__ import annotations

TPS = 705_600_000  # ticks per second


def s_to_ticks(seconds: float) -> int:
    return round(seconds * TPS)


def ticks_to_s(ticks: int) -> float:
    return ticks / TPS


def frame_ticks(fps_num: int, fps_den: int = 1) -> int:
    """Exact tick duration of one frame; exact for every professional rate
    (incl. NTSC 30000/1001)."""
    num = TPS * fps_den
    if num % fps_num == 0:
        return num // fps_num
    return round(num / fps_num)


def snap_to_frame(ticks: int, fps_num: int, fps_den: int = 1) -> int:
    ft = frame_ticks(fps_num, fps_den)
    return round(ticks / ft) * ft
