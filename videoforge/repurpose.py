"""Repurposer: long-form -> ranked, captioned clips (the Opus Clip job,
local and free).

Candidates are sentence-aligned windows over the edited timeline, scored
by hook heuristics (question opens, numbers, direct address, contrast
words), pacing, and self-containedness — optionally re-ranked by an LLM.
Rendering goes through the standard export path with a window."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .core.model import Document
from .core.timebase import ticks_to_s
from .core.transcript import TranscriptWord, build_transcript, group_sentences
from .export import plan_transitions, render_cuts, write_captions
from .providers.llm import LLMProvider, complete_json

# The virality model below is a transparent, evidence-based scoring of the
# controllable drivers of short-form performance — NOT a guarantee of going
# viral (nothing is). The factors encode what actually moves retention and
# shares on TikTok/Reels/Shorts: a scroll-stopping hook in the first seconds
# (the dominant ranking input via early-retention), high-arousal emotion
# (Berger's "Contagious" — awe/anger/excitement get shared, low-arousal does
# not), lively pacing, a completion-friendly length, and a self-contained
# loop that resolves so the clip rewatches instead of confusing.
QUESTION_STARTS = {"what", "why", "how", "did", "do", "does", "have", "has",
                   "can", "is", "are", "would", "should", "who", "ever",
                   "when", "where", "which"}
HOOK_WORDS = {"secret", "mistake", "mistakes", "never", "always", "nobody",
              "everyone", "stop", "truth", "wrong", "actually", "surprising",
              "biggest", "worst", "best", "free", "instantly", "hidden",
              "proven", "guarantee", "guaranteed", "trick", "hack", "hacks",
              "myth", "avoid", "reason", "warning", "before", "listen"}
# multi-word open loops / curiosity gaps — the strongest scroll-stoppers
CURIOSITY_PHRASES = ("the reason", "here's why", "heres why", "what nobody",
                     "no one tells", "nobody tells", "the truth about",
                     "here's the thing", "heres the thing", "what if",
                     "the secret", "turns out", "wait for it", "watch this",
                     "let me show", "you won't believe", "you wont believe",
                     "the problem with", "most people", "here's what",
                     "heres what", "what they don't", "what they dont")
# high-arousal emotional language (drives shares far more than neutral text)
EMOTION_WORDS = {"insane", "crazy", "shocking", "shocked", "unbelievable",
                 "amazing", "incredible", "terrifying", "furious", "angry",
                 "outrageous", "hate", "love", "obsessed", "mind-blowing",
                 "wild", "brutal", "genius", "disaster", "nightmare",
                 "hilarious", "stunned", "epic", "insanely", "ridiculous",
                 "huge", "massive", "urgent", "shockingly", "painful",
                 "life-changing", "game-changer", "desperate", "terrified"}
# resolution words near the end — closes the loop, signals a self-contained clip
PAYOFF_WORDS = {"because", "result", "results", "answer", "means",
                "takeaway", "lesson", "remember", "point", "finally",
                "conclusion", "therefore", "ultimately", "bottom"}
WEAK_STARTS = {"and", "so", "also", "then", "anyway", "okay", "um", "uh",
               "but", "well", "like", "basically"}
DANGLING_STARTS = {"this", "that", "it", "they", "those", "these", "he", "she"}
# weighting of the five factors into the overall 0-100 virality score
VIRAL_WEIGHTS = {"hook": 0.35, "emotion": 0.20, "pace": 0.15,
                 "length": 0.15, "loop": 0.15}


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _norm(t: str) -> str:
    return t.strip().strip(".,!?;:\"'").lower()


@dataclass
class Sentence:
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


def split_sentences(words: list[TranscriptWord]) -> list[Sentence]:
    return [Sentence(g) for g in group_sentences(words)]


@dataclass
class ClipCandidate:
    sentences: list[Sentence]
    score: float = 0.0                       # overall virality score, 0-100
    reasons: list[str] = field(default_factory=list)
    title: str = ""
    factors: dict = field(default_factory=dict)  # per-driver sub-scores, 0-100

    @property
    def t0(self) -> int:
        return self.sentences[0].start

    @property
    def t1(self) -> int:
        return self.sentences[-1].end

    @property
    def duration_s(self) -> float:
        return ticks_to_s(self.t1 - self.t0)

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.sentences)

    def default_title(self) -> str:
        first = self.sentences[0].text.rstrip(".!?")
        return first[:60].strip()


def build_candidates(words: list[TranscriptWord], min_s: float = 15,
                     max_s: float = 60) -> list[ClipCandidate]:
    sents = split_sentences(words)
    step = 2 if len(sents) > 400 else 1  # bound O(n^2) on long episodes
    out: list[ClipCandidate] = []
    for i in range(0, len(sents), step):
        acc: list[Sentence] = []
        for j in range(i, len(sents)):
            if ticks_to_s(sents[j].end - sents[i].start) > max_s:
                break
            acc.append(sents[j])
            if ticks_to_s(acc[-1].end - acc[0].start) >= min_s:
                out.append(ClipCandidate(list(acc)))
    return out


def _hook_factor(c: ClipCandidate, reasons: list[str]) -> float:
    """The first ~3 seconds — the dominant driver of whether a viewer stays."""
    toks = [_norm(w.text) for w in c.sentences[0].words]
    head = toks[0] if toks else ""
    opener = toks[:6]
    text0 = c.sentences[0].text.lower()
    is_num = any(t.isdigit() or t.rstrip("%s").isdigit() for t in opener)
    # (condition, points, reason) — evidence-ordered, additive
    rules = [
        (head in QUESTION_STARTS or text0.rstrip().endswith("?"),
         42, "question hook"),
        (any(p in text0 for p in CURIOSITY_PHRASES), 34, "curiosity gap"),
        (is_num, 24, "number in hook"),
        (any(t in ("you", "your", "you're", "youre") for t in opener),
         18, "direct address"),
        (any(t in HOOK_WORDS for t in toks), 20, "hook word"),
        (head in ("stop", "wait", "listen", "look", "never"),
         14, "pattern interrupt"),
        (head in WEAK_STARTS, -40, "weak opener"),
        (head in DANGLING_STARTS, -26, "dangling reference"),
    ]
    s = 22.0  # neutral opener baseline
    for hit, pts, reason in rules:
        if hit:
            s += pts
            reasons.append(reason)
    return _clamp(s)


def _emotion_factor(c: ClipCandidate, reasons: list[str]) -> float:
    """High-arousal language drives shares; neutral narration doesn't."""
    toks = [_norm(w.text) for s in c.sentences for w in s.words]
    hits = sum(1 for t in toks if t in EMOTION_WORDS)
    if not hits:
        return 18.0
    reasons.append("high-energy language")
    return _clamp(34 + hits * 20)


def _pace_factor(c: ClipCandidate) -> float:
    """Lively delivery keeps watch-time up; too slow or too rushed loses it."""
    wps = sum(len(s.words) for s in c.sentences) / max(c.duration_s, 0.1)
    if 2.3 <= wps <= 3.6:
        return 100.0
    return _clamp(100 - (2.3 - wps) * 55) if wps < 2.3 \
        else _clamp(100 - (wps - 3.6) * 45)


def _length_factor(c: ClipCandidate) -> float:
    """Short-form completion peaks in a tight window; longer clips get dropped."""
    d = c.duration_s
    if 15 <= d <= 34:
        return 100.0
    return _clamp(100 - (15 - d) * 5) if d < 15 else _clamp(100 - (d - 34) * 3)


def _loop_factor(c: ClipCandidate, reasons: list[str]) -> float:
    """Self-contained clips that resolve get rewatched and shared; ones that
    end mid-thought confuse and get scrolled past."""
    last = c.sentences[-1]
    last_toks = [_norm(w.text) for w in last.words]
    ends_clean = last.text.rstrip().endswith((".", "!", "?"))
    payoff = any(t in PAYOFF_WORDS for t in last_toks)
    s = 50.0 + (25 if ends_clean else -25)
    if payoff:
        s += 25
        reasons.append("clear payoff")
    return _clamp(s)


def score_candidate(c: ClipCandidate) -> ClipCandidate:
    """Score a candidate 0-100 on the controllable drivers of short-form
    performance, exposing the per-factor breakdown for transparency."""
    reasons: list[str] = []
    factors = {
        "hook": _hook_factor(c, reasons),
        "emotion": _emotion_factor(c, reasons),
        "pace": _pace_factor(c),
        "length": _length_factor(c),
        "loop": _loop_factor(c, reasons),
    }
    c.factors = {k: round(v) for k, v in factors.items()}
    c.score = round(sum(VIRAL_WEIGHTS[k] * v for k, v in factors.items()), 1)
    c.reasons = reasons
    c.title = c.default_title()
    return c


def _overlap(a: ClipCandidate, b: ClipCandidate) -> float:
    inter = min(a.t1, b.t1) - max(a.t0, b.t0)
    if inter <= 0:
        return 0.0
    return inter / min(a.t1 - a.t0, b.t1 - b.t0)


def query_boost(c: ClipCandidate, terms: list[str]) -> ClipCandidate:
    """Topic steering ("find the moments about pricing"): each distinct
    query term found in the window adds to the score. Pure text match —
    no model, no cost — applied after the heuristic score."""
    tokens = {_norm(w.text) for s in c.sentences for w in s.words}
    hits = [t for t in terms if t in tokens]
    if hits:
        c.score = round(min(c.score + 8 * len(hits), 100), 1)
        c.factors["topic"] = round(_clamp(50 + 25 * len(hits)))
        c.reasons.append("matches " + ", ".join(f"‘{h}’" for h in hits[:3]))
    return c


def select_candidates(cands: list[ClipCandidate], count: int,
                      max_overlap: float = 0.25,
                      query: str = "") -> list[ClipCandidate]:
    terms = [_norm(t) for t in query.split() if _norm(t)]
    ranked = sorted((query_boost(score_candidate(c), terms) for c in cands),
                    key=lambda c: c.score, reverse=True)
    chosen: list[ClipCandidate] = []
    for c in ranked:
        if all(_overlap(c, prev) <= max_overlap for prev in chosen):
            chosen.append(c)
        if len(chosen) >= count:
            break
    return sorted(chosen, key=lambda c: c.t0)


def llm_rescore(llm: LLMProvider, cands: list[ClipCandidate],
                top_k: int = 12) -> list[ClipCandidate]:
    """Blend heuristic scores with an LLM judgment of hook strength and
    self-containedness; also collects better titles."""
    pool = sorted((score_candidate(c) for c in cands),
                  key=lambda c: c.score, reverse=True)[:top_k]
    listing = "\n\n".join(f"[{i}] ({c.duration_s:.0f}s) {c.text}"
                          for i, c in enumerate(pool))
    data = complete_json(llm, (
        "Rate each candidate short-form clip 0-10 for scroll-stopping hook "
        "strength and self-containedness (works with zero prior context), "
        "and give each a punchy title under 50 characters.\n\n"
        f"{listing}\n\n"
        'Return ONLY: {"clips": [{"index": 0, "score": 0.0, "title": "..."}]}'))
    for entry in data.get("clips", []):
        try:
            c = pool[int(entry["index"])]
        except (KeyError, ValueError, IndexError):
            continue
        # blend the heuristic (0-100) with the LLM's 0-10 judgment, scaled up
        llm_100 = _clamp(float(entry.get("score", 0)) * 10)
        c.score = round(0.5 * c.score + 0.5 * llm_100, 1)
        c.factors["llm"] = round(llm_100)
        if entry.get("title"):
            c.title = str(entry["title"])[:60]
        c.reasons.append("llm ranked")
    return pool


def cut_clips(doc: Document, out_dir: Path, sequence_id: str | None = None,
              count: int = 3, min_s: float = 15, max_s: float = 60,
              preset: str = "shorts", captions: str = "karaoke",
              llm: LLMProvider | None = None, log=print) -> list[dict]:
    seq_id = sequence_id or doc.root_sequence_id
    words = build_transcript(doc, seq_id)
    if not words:
        raise ValueError("no transcript — repurposing needs word timings")
    cands = build_candidates(words, min_s=min_s, max_s=max_s)
    if not cands:
        raise ValueError(f"no candidate windows between {min_s}s and {max_s}s "
                         "— source may be too short")
    if llm is not None:
        cands = llm_rescore(llm, cands)
    chosen = select_candidates(cands, count)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    portrait = preset in ("shorts", "reels", "tiktok")
    manifest = []
    for idx, cand in enumerate(chosen, 1):
        name = f"clip_{idx:02d}.mp4"
        cap = None
        if captions != "none":
            trans = plan_transitions(doc, seq_id, window=(cand.t0, cand.t1))
            cap = write_captions(doc, seq_id, out_dir,
                                 orientation="portrait" if portrait else "landscape",
                                 style=captions, window=(cand.t0, cand.t1),
                                 transitions=trans,
                                 filename=f"clip_{idx:02d}.ass")
        stats = render_cuts(doc, out_dir / name, sequence_id=seq_id,
                            window=(cand.t0, cand.t1), preset=preset,
                            captions=cap, log=log)
        manifest.append({
            "file": name, "title": cand.title,
            "start_s": round(ticks_to_s(cand.t0), 2),
            "end_s": round(ticks_to_s(cand.t1), 2),
            "duration_s": round(stats["duration_s"], 2),
            "score": cand.score, "reasons": cand.reasons,
            "text": cand.text,
        })
        log(f"clips: {name} [{manifest[-1]['start_s']:.1f}s-"
            f"{manifest[-1]['end_s']:.1f}s] score {cand.score} — {cand.title}")
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2),
                                           encoding="utf-8")
    return manifest
