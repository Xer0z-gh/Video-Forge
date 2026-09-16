"""Caption assembly from transcript words — pure timeline math + string
formatting, shared by the export path and the repurposer.

Two looks: `ass_static` (clean lines) and `ass_karaoke` (per-word
highlight sweep, the shorts/CapCut convention). Word timing comes from
the transcript surface, so captions always match the *edited* timeline."""

from __future__ import annotations

from dataclasses import dataclass

from .timebase import TPS
from .transcript import TranscriptWord


@dataclass
class CaptionGroup:
    words: list[TranscriptWord]

    @property
    def start(self) -> int:
        return self.words[0].start

    @property
    def end(self) -> int:
        return self.words[-1].end

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


def group_transcript(words: list[TranscriptWord], max_chars: int = 38,
                     max_words: int = 7,
                     max_dur_s: float = 4.0) -> list[CaptionGroup]:
    groups: list[CaptionGroup] = []
    buf: list[TranscriptWord] = []

    def flush():
        if buf:
            groups.append(CaptionGroup(list(buf)))
            buf.clear()

    for w in words:
        if buf:
            text_len = len(" ".join(x.text for x in buf)) + 1 + len(w.text)
            if (len(buf) >= max_words or text_len > max_chars
                    or (w.end - buf[0].start) > max_dur_s * TPS):
                flush()
        buf.append(w)
        if w.text[-1:] in ".!?" and len(buf) >= 2:
            flush()
    flush()
    return groups


# ------------------------------------------------------------- formatting

def _ts_ass(ticks: int) -> str:
    cs = round(ticks / TPS * 100)
    h, rem = divmod(cs, 360_000)
    m, rem = divmod(rem, 6_000)
    s, cs = divmod(rem, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def _ts_srt(ticks: int) -> str:
    ms = round(ticks / TPS * 1000)
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _esc(text: str) -> str:
    # ASS override-block and escape characters must not leak from words
    return text.replace("{", "(").replace("}", ")").replace("\\", "/")


def _header(playw: int, playh: int, fontsize: int, margin_v: int,
            outline: float, primary: str, secondary: str) -> str:
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {playw}
PlayResY: {playh}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Arial,{fontsize},{primary},{secondary},&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},1.5,2,90,90,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _style(portrait: bool, karaoke: bool) -> dict:
    if portrait:
        # highlight sweep lands ~62% down the frame — the shorts convention
        return dict(playw=1080, playh=1920, fontsize=82, margin_v=720,
                    outline=4.5,
                    primary="&H000AD6FF" if karaoke else "&H00FFFFFF",
                    secondary="&H00FFFFFF")
    return dict(playw=1920, playh=1080, fontsize=64, margin_v=88, outline=3.4,
                primary="&H000AD6FF" if karaoke else "&H00FFFFFF",
                secondary="&H00FFFFFF")


def ass_static(groups: list[CaptionGroup], portrait: bool = False,
               uppercase: bool | None = None) -> str:
    upper = portrait if uppercase is None else uppercase
    events = []
    for g in groups:
        text = _esc(g.text.upper() if upper else g.text)
        events.append(f"Dialogue: 0,{_ts_ass(g.start)},{_ts_ass(g.end)},"
                      f"Cap,,0,0,0,,{text}")
    return _header(**_style(portrait, karaoke=False)) + "\n".join(events) + "\n"


def ass_karaoke(groups: list[CaptionGroup], portrait: bool = True,
                uppercase: bool = True) -> str:
    """Per-word highlight: text renders in SecondaryColour and sweeps to
    PrimaryColour word by word via \\k timing."""
    events = []
    for g in groups:
        ws = g.words
        parts = []
        for i, w in enumerate(ws):
            dur = (ws[i + 1].start - w.start) if i + 1 < len(ws) else (w.end - w.start)
            cs = max(round(dur / TPS * 100), 1)
            text = _esc(w.text.upper() if uppercase else w.text)
            parts.append("{\\k" + str(cs) + "}" + text)
        events.append(f"Dialogue: 0,{_ts_ass(g.start)},{_ts_ass(g.end)},"
                      f"Cap,,0,0,0,," + " ".join(parts))
    return _header(**_style(portrait, karaoke=True)) + "\n".join(events) + "\n"


def srt(groups: list[CaptionGroup]) -> str:
    return "\n".join(f"{i}\n{_ts_srt(g.start)} --> {_ts_srt(g.end)}\n{g.text}\n"
                     for i, g in enumerate(groups, 1))
