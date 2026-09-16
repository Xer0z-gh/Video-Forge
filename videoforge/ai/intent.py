"""Intent compiler — natural language → previewable op-changeset.

The safety boundary: the LLM never emits operations. It picks from a
FIXED intent vocabulary with typed params (or a pattern parser does,
offline). A deterministic resolver turns each intent into a validated
CompositeOp via the kernel's edit builders. A malformed or hostile model
reply can, at worst, select a no-op — it can never corrupt the timeline.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..core.edits import cut_spans, ripple_delete
from ..core.model import Document
from ..core.ops import CompositeOp, Op, OpError
from ..core.timebase import s_to_ticks, ticks_to_s
from ..core.transcript import (build_transcript, cut_words, find_phrase,
                               group_sentences, remove_fillers,
                               tighten_silences)
from ..providers.llm import LLMProvider, complete_json
from .changeset import Changeset, build_changeset


class IntentError(RuntimeError):
    pass


# The published vocabulary. Each entry documents itself to the LLM.
INTENTS: dict[str, str] = {
    "remove_fillers": "Remove all filler words (um, uh, er, hmm). No params.",
    "tighten_silences": "Shorten pauses longer than min_gap_s. "
                        "params: min_gap_s (default 0.6), keep_s (default 0.25).",
    "cut_phrase": "Cut the first occurrence of an exact spoken phrase. "
                  "params: phrase (string).",
    "cut_sentences_about": "Cut whole sentences whose text contains a keyword "
                           "or short substring. params: contains (string).",
    "trim_start": "Ripple-delete dead air / preamble from the start. "
                  "params: seconds (float, OPTIONAL — omit to auto-detect the "
                  "silence before the first word).",
    "trim_end": "Ripple-delete trailing dead air from the end. "
                "params: seconds (float, OPTIONAL — omit to auto-detect the "
                "silence after the last word).",
    "keep_range": "Keep only a time range, cutting everything outside it. "
                  "params: start_s (float), end_s (float).",
}


@dataclass
class ResolvedIntent:
    name: str
    params: dict
    op: CompositeOp | Op | None
    description: str


def _seq(doc: Document, seq_id: str):
    if seq_id not in doc.sequences:
        raise IntentError(f"no sequence {seq_id!r}")
    return doc.sequences[seq_id]


def register_intent(name: str, description: str, resolver) -> None:
    """Add an intent to the copilot vocabulary (plugin SDK). `resolver` is
    fn(doc, seq_id, params) -> (CompositeOp|Op|None, description). It must
    build ops through the kernel's edit builders, never mutate the doc."""
    if name in _RESOLVERS:
        if _RESOLVERS[name] is resolver:
            return  # idempotent: re-registering the same intent is a no-op
        raise IntentError(f"intent {name!r} is already registered")
    if not callable(resolver):
        raise IntentError("resolver must be callable")
    _RESOLVERS[name] = resolver
    INTENTS[name] = description


def resolve_intent(doc: Document, seq_id: str, name: str,
                   params: dict) -> ResolvedIntent:
    """Turn one intent into a validated op against `doc` (unmutated)."""
    params = params or {}
    fn = _RESOLVERS.get(name)
    if fn is None:
        raise IntentError(f"unknown intent {name!r}")
    try:
        op, desc = fn(doc, seq_id, params)
    except OpError as e:
        raise IntentError(str(e)) from None
    return ResolvedIntent(name, params, op, desc)


# ------------------------------------------------------------- resolvers

def _r_remove_fillers(doc, seq_id, p):
    op, n = remove_fillers(doc, seq_id)
    return op, f"remove {n} filler word(s)"


def _r_tighten_silences(doc, seq_id, p):
    op, n = tighten_silences(doc, seq_id,
                             min_gap_s=float(p.get("min_gap_s", 0.6)),
                             keep_s=float(p.get("keep_s", 0.25)))
    return op, f"tighten {n} pause(s)"


def _r_cut_phrase(doc, seq_id, p):
    phrase = str(p.get("phrase", "")).strip()
    if not phrase:
        raise IntentError("cut_phrase needs a 'phrase'")
    hit = find_phrase(build_transcript(doc, seq_id), phrase)
    if hit is None:
        raise IntentError(f"phrase not found: {phrase!r}")
    return cut_words(doc, seq_id, hit), f"cut the phrase {phrase!r}"


def _r_cut_sentences_about(doc, seq_id, p):
    needle = str(p.get("contains", "")).strip().lower()
    if not needle:
        raise IntentError("cut_sentences_about needs 'contains'")
    words = build_transcript(doc, seq_id)
    spans, n = [], 0
    for sent in group_sentences(words):
        text = " ".join(w.text for w in sent).lower()
        if needle in text:
            spans.append((sent[0].start, sent[-1].end))
            n += 1
    if not spans:
        raise IntentError(f"no sentence contains {needle!r}")
    return cut_spans(doc, seq_id, spans), f"cut {n} sentence(s) about {needle!r}"


_TRIM_KEEP_S = 0.3  # breathing room left when auto-detecting dead air


def _r_trim_start(doc, seq_id, p):
    secs = p.get("seconds")
    if secs is None:  # auto-detect: cut up to just before the first spoken word
        words = build_transcript(doc, seq_id)
        if not words:
            raise IntentError("no transcript to detect a preamble from")
        t1 = words[0].start - s_to_ticks(_TRIM_KEEP_S)
        if t1 <= 0:
            raise IntentError("no dead air at the start")
        return ripple_delete(doc, seq_id, 0, t1), \
            f"trim {ticks_to_s(t1):.2f}s of dead air from the start"
    secs = float(secs)
    if secs <= 0:
        raise IntentError("trim_start needs positive 'seconds'")
    t1 = min(s_to_ticks(secs), _seq(doc, seq_id).duration())
    return ripple_delete(doc, seq_id, 0, t1), f"trim {secs:.2f}s from the start"


def _r_trim_end(doc, seq_id, p):
    dur = _seq(doc, seq_id).duration()
    secs = p.get("seconds")
    if secs is None:  # auto-detect: cut from just after the last spoken word
        words = build_transcript(doc, seq_id)
        if not words:
            raise IntentError("no transcript to detect trailing air from")
        t0 = words[-1].end + s_to_ticks(_TRIM_KEEP_S)
        if t0 >= dur:
            raise IntentError("no dead air at the end")
        return ripple_delete(doc, seq_id, t0, dur), \
            f"trim {ticks_to_s(dur - t0):.2f}s of dead air from the end"
    secs = float(secs)
    if secs <= 0:
        raise IntentError("trim_end needs positive 'seconds'")
    t0 = max(0, dur - s_to_ticks(secs))
    return ripple_delete(doc, seq_id, t0, dur), f"trim {secs:.2f}s from the end"


def _r_keep_range(doc, seq_id, p):
    try:
        start = s_to_ticks(float(p["start_s"]))
        end = s_to_ticks(float(p["end_s"]))
    except (KeyError, TypeError, ValueError):
        raise IntentError("keep_range needs start_s and end_s") from None
    dur = _seq(doc, seq_id).duration()
    if not (0 <= start < end <= dur):
        raise IntentError("keep_range must satisfy 0 <= start_s < end_s <= duration")
    spans = []
    if end < dur:
        spans.append((end, dur))
    if start > 0:
        spans.append((0, start))
    return cut_spans(doc, seq_id, spans), \
        f"keep {ticks_to_s(start):.2f}s–{ticks_to_s(end):.2f}s, cut the rest"


_RESOLVERS = {
    "remove_fillers": _r_remove_fillers,
    "tighten_silences": _r_tighten_silences,
    "cut_phrase": _r_cut_phrase,
    "cut_sentences_about": _r_cut_sentences_about,
    "trim_start": _r_trim_start,
    "trim_end": _r_trim_end,
    "keep_range": _r_keep_range,
}


# ----------------------------------------------------- request compilation

def compile_intents(doc: Document, seq_id: str,
                    intents: list[dict]) -> Changeset | None:
    """Chain a list of {intent, params} into one atomic changeset. Each
    intent is resolved against a running copy so later coordinates stay
    valid; the combined op is what gets journaled."""
    work = doc.copy()
    parts: list[Op] = []
    descs: list[str] = []
    skipped: list[str] = []
    for entry in intents:
        name = entry.get("intent") or entry.get("name")
        if not name:
            continue
        # tolerant: a single unresolvable intent (phrase not found, no dead
        # air) is skipped, not fatal — the rest of the request still applies
        try:
            resolved = resolve_intent(work, seq_id, name, entry.get("params", {}))
        except IntentError as e:
            skipped.append(f"{name}: {e}")
            continue
        if resolved.op is None:
            continue
        resolved.op.apply(work)
        parts.append(resolved.op)
        descs.append(resolved.description)
    if not parts:
        return None
    combined = CompositeOp.build(parts)
    return build_changeset(doc, seq_id, combined, kind="intent",
                           title="; ".join(descs),
                           source={"intents": intents, "skipped": skipped})


def _transcript_digest(doc: Document, seq_id: str,
                       max_chars: int = 9600) -> str:
    words = build_transcript(doc, seq_id)
    out, line, start = [], [], None
    for w in words:
        if start is None:
            start = w.start
        line.append(w.text)
        if w.text[-1:] in ".!?" or len(line) >= 14:
            out.append(f"[{ticks_to_s(start):.1f}s] {' '.join(line)}")
            line, start = [], None
    if line:
        out.append(f"[{ticks_to_s(start or 0):.1f}s] {' '.join(line)}")
    return "\n".join(out)[:max_chars]


def compile_request(doc: Document, seq_id: str, request: str,
                    llm: LLMProvider, style_hint: str = "") -> Changeset | None:
    """Natural-language request → changeset, via the LLM as an intent
    router (never an op author)."""
    vocab = "\n".join(f"- {k}: {v}" for k, v in INTENTS.items())
    digest = _transcript_digest(doc, seq_id)
    hint = f"\nEditor's known preferences: {style_hint}\n" if style_hint else ""
    prompt = (
        "You are an editing copilot. Translate the user's request into a "
        "sequence of edit intents from this fixed vocabulary. Use ONLY these "
        f"intents:\n{vocab}\n{hint}\n"
        f"Transcript (timestamps are seconds on the current timeline):\n"
        f"{digest}\n\n"
        f'User request: "{request}"\n\n'
        'Respond with ONLY JSON: {"intents": [{"intent": "name", '
        '"params": {...}}]}. Order matters; use [] if nothing applies.')
    data = complete_json(llm, prompt)
    intents = data.get("intents", [])
    if not isinstance(intents, list) or not intents:
        return None
    return compile_intents(doc, seq_id, intents)
