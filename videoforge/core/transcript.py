"""Transcript surface v1 — the first intent surface of the AI copilot.

Maps word-level timings (from TTS metadata today, Whisper in S2) onto the
timeline through clip geometry, then compiles text-level intents — "cut
this word", "remove fillers", "tighten pauses" — into atomic op bundles.
Pure timeline math: no models, no media I/O, fully unit-testable."""

from __future__ import annotations

from dataclasses import dataclass

from .edits import cut_spans
from .model import Document
from .ops import CompositeOp
from .timebase import s_to_ticks

FILLERS = {"um", "uh", "uhm", "er", "erm", "ah", "hmm"}
MERGE_GAP_S = 0.08   # adjacent cut words closer than this merge into one span
TAIL_GAP_S = 0.35    # breathing room after generated narration (voice stage
                     # pads each scene by this; estimation must exclude it)


@dataclass
class TranscriptWord:
    text: str
    start: int  # timeline ticks
    end: int
    clip_id: str
    track_id: str


def _norm(text: str) -> str:
    return text.strip().strip(".,!?;:\"'").lower()


def estimate_word_dicts(text: str, duration_s: float,
                        lead_pad_s: float = 0.05) -> list[dict]:
    """Distribute words across a known speech duration proportionally to
    word length, in the asset-metadata shape ({word, start, end} seconds).
    Fallback for TTS/STT engines that report no word boundaries."""
    words = text.split()
    if not words or duration_s <= 0:
        return []
    weights = [len(w) + 1 for w in words]
    total = sum(weights)
    usable = max(duration_s - lead_pad_s, 0.1)
    out, t = [], lead_pad_s
    for w, wt in zip(words, weights):
        d = usable * wt / total
        out.append({"word": w, "start": round(t, 3), "end": round(t + d, 3)})
        t += d
    return out


def build_transcript(doc: Document, sequence_id: str,
                     track_kind: str = "audio") -> list[TranscriptWord]:
    """Project word timings stored in asset metadata (seconds, media-relative)
    onto the timeline through each clip's start/in_point/speed."""
    words: list[TranscriptWord] = []
    for track in doc.sequence(sequence_id).tracks:
        if track.kind != track_kind:
            continue
        for clip in track.clips:
            if clip.source.get("type") != "asset":
                continue
            asset = doc.assets.get(clip.source["ref"])
            if asset is None:
                continue
            media_start = clip.in_point
            media_end = clip.in_point + round(clip.duration * clip.speed)
            for w in asset.meta.get("words", []):
                ws, we = s_to_ticks(w["start"]), s_to_ticks(w["end"])
                if we <= media_start or ws >= media_end:
                    continue  # word lies in a trimmed-away part of the media
                tl_start = clip.start + round((max(ws, media_start) - media_start)
                                              / clip.speed)
                tl_end = clip.start + round((min(we, media_end) - media_start)
                                            / clip.speed)
                if tl_end > tl_start:
                    words.append(TranscriptWord(w["word"], tl_start, tl_end,
                                                clip.id, track.id))
    words.sort(key=lambda w: w.start)
    return words


def merge_spans(spans: list[tuple[int, int]],
                gap: int = s_to_ticks(MERGE_GAP_S)) -> list[tuple[int, int]]:
    if not spans:
        return []
    spans = sorted(spans)
    merged = [list(spans[0])]
    for s, e in spans[1:]:
        if s - merged[-1][1] <= gap:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def word_cut_spans(words: list[TranscriptWord]) -> list[tuple[int, int]]:
    return merge_spans([(w.start, w.end) for w in words])


def filler_words(transcript: list[TranscriptWord],
                 fillers: set[str] = FILLERS) -> list[TranscriptWord]:
    return [w for w in transcript if _norm(w.text) in fillers]


def silence_spans(transcript: list[TranscriptWord], min_gap_s: float = 0.6,
                  keep_s: float = 0.2) -> list[tuple[int, int]]:
    """Gaps between consecutive words longer than min_gap, shortened to keep
    `keep_s` of breathing room on each side. Spans may cross clip boundaries
    — ripple handles that."""
    min_gap, keep = s_to_ticks(min_gap_s), s_to_ticks(keep_s)
    spans = []
    for a, b in zip(transcript, transcript[1:]):
        gap = b.start - a.end
        if gap > min_gap:
            s, e = a.end + keep, b.start - keep
            if e > s:
                spans.append((s, e))
    return spans


def group_sentences(words: list[TranscriptWord]) -> list[list[TranscriptWord]]:
    """Split a word stream into sentences on terminal punctuation."""
    out: list[list[TranscriptWord]] = []
    buf: list[TranscriptWord] = []
    for w in words:
        buf.append(w)
        if w.text[-1:] in ".!?":
            out.append(buf)
            buf = []
    if buf:
        out.append(buf)
    return out


def find_phrase(transcript: list[TranscriptWord],
                phrase: str) -> list[TranscriptWord] | None:
    """First occurrence of a word sequence (punctuation/case-insensitive)."""
    target = [_norm(w) for w in phrase.split() if _norm(w)]
    if not target:
        return None
    norm = [_norm(w.text) for w in transcript]
    for i in range(len(norm) - len(target) + 1):
        if norm[i:i + len(target)] == target:
            return transcript[i:i + len(target)]
    return None


# ------------------------------------------------------------- op compilers

def cut_words(doc: Document, sequence_id: str,
              words: list[TranscriptWord]) -> CompositeOp | None:
    spans = word_cut_spans(words)
    return cut_spans(doc, sequence_id, spans) if spans else None


def remove_fillers(doc: Document, sequence_id: str,
                   fillers: set[str] = FILLERS) -> tuple[CompositeOp | None, int]:
    hits = filler_words(build_transcript(doc, sequence_id), fillers)
    return cut_words(doc, sequence_id, hits), len(hits)


def tighten_silences(doc: Document, sequence_id: str, min_gap_s: float = 0.6,
                     keep_s: float = 0.2) -> tuple[CompositeOp | None, int]:
    spans = silence_spans(build_transcript(doc, sequence_id), min_gap_s, keep_s)
    if not spans:
        return None, 0
    return cut_spans(doc, sequence_id, spans), len(spans)
