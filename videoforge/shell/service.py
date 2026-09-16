"""KernelService — the editor API, transport-agnostic and fully testable.

Every mutation goes through the EditSession as a journaled operation, so
the shell inherits undo/redo, version history, and crash recovery for
free. The UI speaks *seconds*; this layer converts to/from integer ticks
so JS never handles unsafe-large tick integers (see docs/VISION.md time
model)."""

from __future__ import annotations

from pathlib import Path

from ..ai import Changeset, StyleMemory, analyze, compile_request
from ..core import EditSession
from ..core.edits import ripple_delete
from ..core.model import Document
from ..core.ops import (AddEffect, CompositeOp, MoveClip, RemoveEffect,
                        SetClipLink, SetClipProperty, SetTrackFlag, SplitClip,
                        TrimClip, op_from_dict, OpError)
from ..core.model import EffectInstance, Property, new_id
from ..export import COLOR_DEFAULTS, COLOR_RANGES, clip_color_values
from ..core.timebase import s_to_ticks, ticks_to_s
from ..core.transcript import (build_transcript, cut_words, remove_fillers,
                               tighten_silences)


class ServiceError(RuntimeError):
    """A request-level error (bad params, invalid edit) — never a 500."""


def _round_s(ticks: int) -> float:
    return round(ticks_to_s(ticks), 6)


class KernelService:
    def __init__(self, session: EditSession, llm=None,
                 memory_path: Path | None = None,
                 project_dir: Path | None = None,
                 previews: dict | None = None, render_queue=None):
        self.session = session
        self.llm = llm
        self.memory = StyleMemory(memory_path) if memory_path else None
        self.project_dir = Path(project_dir) if project_dir else None
        self.previews = previews or {}
        self.render_queue = render_queue
        self._render_seq = 0
        self._pending: dict[str, Changeset] = {}  # proposed, not yet applied

    @property
    def doc(self) -> Document:
        return self.session.doc

    # ---------------------------------------------------------------- read
    def state(self) -> dict:
        doc = self.doc
        seq_id = doc.root_sequence_id
        seq = doc.sequences.get(seq_id) if seq_id else None
        transcript = []
        if seq is not None:
            for i, w in enumerate(build_transcript(doc, seq_id)):
                transcript.append({
                    "index": i, "text": w.text,
                    "start_s": _round_s(w.start), "end_s": _round_s(w.end),
                    "clip_id": w.clip_id, "track_id": w.track_id})
        return {
            "name": doc.name,
            "revision": doc.revision,
            "undo_depth": len(self.session.undo_stack),
            "redo_depth": len(self.session.redo_stack),
            "sequence": self._sequence_state(seq),
            "transcript": transcript,
            "plugin_commands": self.plugin_commands(),
            "assets": {aid: {
                "duration_s": _round_s(a.duration),
                "peaks_per_second": self.previews.get(aid, {}).get("peaks_per_second", 0),
                "peaks_count": self.previews.get(aid, {}).get("peaks_count", 0),
                "thumbs": self.previews.get(aid, {}).get("thumbs", 0),
                "thumb_interval_s": self.previews.get(aid, {}).get("interval_s", 0),
            } for aid, a in doc.assets.items()},
            "renders": (self.render_queue.counts() if self.render_queue
                        else {"active": 0, "total": 0}),
            "media_asset": self._media_asset(seq),
        }

    def _media_asset(self, seq) -> str | None:
        """The single source asset the program monitor can play, if the
        project has exactly one (the forge single-recording case)."""
        if seq is None or self.project_dir is None:
            return None
        refs = {c.source.get("ref") for t in seq.tracks for c in t.clips
                if c.source.get("type") == "asset"}
        return next(iter(refs)) if len(refs) == 1 else None

    def _sequence_state(self, seq) -> dict | None:
        if seq is None:
            return None
        fmt = seq.format
        return {
            "id": seq.id, "name": seq.name,
            "duration_s": _round_s(seq.duration()),
            "format": {"width": fmt.width, "height": fmt.height,
                       "fps": round(fmt.fps_num / fmt.fps_den, 3)},
            "tracks": [{
                "id": t.id, "kind": t.kind, "name": t.name,
                "muted": t.muted, "locked": t.locked,
                "clips": [{
                    "id": c.id, "name": c.name or c.id,
                    "start_s": _round_s(c.start),
                    "duration_s": _round_s(c.duration),
                    "in_point_s": _round_s(c.in_point),
                    "enabled": c.enabled,
                    "source": c.source,
                    "effects": [e.kind for e in c.effects],
                    "transition": (c.properties["transition"].value
                                   if "transition" in c.properties else None),
                    "link_group": c.link_group,
                    "color": clip_color_values(c),
                } for c in t.clips],
            } for t in seq.tracks],
        }

    # -------------------------------------------------------------- mutate
    def dispatch_raw(self, op_dict: dict) -> dict:
        """Escape hatch: apply a raw op (the kernel's native API)."""
        try:
            op = op_from_dict(op_dict)
        except OpError as e:
            raise ServiceError(str(e)) from None
        return self._commit(lambda: self.session.dispatch(op))

    def undo(self) -> dict:
        return self._commit(self.session.undo, note="nothing to undo")

    def redo(self) -> dict:
        return self._commit(self.session.redo, note="nothing to redo")

    def run_edit(self, name: str, params: dict) -> dict:
        builder = getattr(self, f"_edit_{name}", None)
        if builder is None:
            raise ServiceError(f"unknown edit {name!r}")
        return builder(params or {})

    # ------------------------------------------------- named edit builders
    def _seq_id(self, params: dict) -> str:
        sid = params.get("sequence_id") or self.doc.root_sequence_id
        if sid is None or sid not in self.doc.sequences:
            raise ServiceError("no such sequence")
        return sid

    def _edit_remove_fillers(self, params: dict) -> dict:
        seq_id = self._seq_id(params)
        op, n = remove_fillers(self.doc, seq_id)
        if op is None:
            return {**self.state(), "message": "no filler words found"}
        return self._commit(lambda: self.session.dispatch(op),
                            message=f"removed {n} filler word(s)")

    def _edit_tighten_silences(self, params: dict) -> dict:
        seq_id = self._seq_id(params)
        op, n = tighten_silences(self.doc, seq_id,
                                 min_gap_s=float(params.get("min_gap_s", 0.6)),
                                 keep_s=float(params.get("keep_s", 0.25)))
        if op is None:
            return {**self.state(), "message": "no long pauses found"}
        return self._commit(lambda: self.session.dispatch(op),
                            message=f"tightened {n} pause(s)")

    def _edit_cut_words(self, params: dict) -> dict:
        seq_id = self._seq_id(params)
        indices = params.get("indices") or []
        words = build_transcript(self.doc, seq_id)
        try:
            numeric = [int(i) for i in indices]
        except (TypeError, ValueError):
            raise ServiceError("word indices must be integers") from None
        if any(i < 0 or i >= len(words) for i in numeric):
            raise ServiceError("word selection is stale — reload")
        selected = [words[i] for i in numeric]
        op = cut_words(self.doc, seq_id, selected)
        if op is None:
            return {**self.state(), "message": "no words selected"}
        return self._commit(lambda: self.session.dispatch(op),
                            message=f"cut {len(selected)} word(s)")

    def _edit_ripple_delete(self, params: dict) -> dict:
        seq_id = self._seq_id(params)
        try:
            t0 = s_to_ticks(float(params["t0_s"]))
            t1 = s_to_ticks(float(params["t1_s"]))
        except (KeyError, TypeError, ValueError):
            raise ServiceError("ripple_delete needs t0_s and t1_s") from None
        try:
            op = ripple_delete(self.doc, seq_id, t0, t1,
                               params.get("track_ids"))
        except OpError as e:
            raise ServiceError(str(e)) from None
        return self._commit(lambda: self.session.dispatch(op),
                            message="ripple delete")

    # -- A/V linking: a clip and its linked partners (same link_group across
    #    tracks) move/trim/split as one, unless the request opts out with
    #    {"linked": false} (the shell's Linked-Selection toggle off).
    def _linking(self, params: dict) -> bool:
        return bool(params.get("linked", True))

    def _link_partners(self, seq_id: str, track_id: str, clip) -> list:
        if not clip.link_group:
            return []
        return [(t.id, c)
                for t in self.doc.sequences[seq_id].tracks
                for c in t.clips
                if c.link_group == clip.link_group
                and not (t.id == track_id and c.id == clip.id)]

    def _edit_split(self, params: dict) -> dict:
        seq_id = self._seq_id(params)
        track_id = params["track_id"]
        clip = self.doc.clip(seq_id, track_id, params["clip_id"])
        at = s_to_ticks(float(params["at_s"]))
        new_main = new_id()
        main = SplitClip(sequence_id=seq_id, track_id=track_id,
                         clip_id=clip.id, at=at, new_clip_id=new_main)
        if not (self._linking(params) and clip.link_group):
            return self._commit(lambda: self.session.dispatch(main),
                                message="split")
        # split every partner that spans the point too, then regroup the
        # right halves (which inherit the old group) into a fresh group so
        # the two sides stay independently linked
        ops, rights = [main], [(track_id, new_main)]
        for ptid, pc in self._link_partners(seq_id, track_id, clip):
            if pc.start < at < pc.start + pc.duration:
                nid = new_id()
                ops.append(SplitClip(sequence_id=seq_id, track_id=ptid,
                                     clip_id=pc.id, at=at, new_clip_id=nid))
                rights.append((ptid, nid))
        new_group = new_id()
        for rtid, rid in rights:
            ops.append(SetClipLink(sequence_id=seq_id, track_id=rtid,
                                   clip_id=rid, value=new_group))
        op = CompositeOp.build(ops)
        return self._commit(lambda: self.session.dispatch(op),
                            message="split (linked)")

    def _edit_move(self, params: dict) -> dict:
        seq_id = self._seq_id(params)
        track_id = params["track_id"]
        clip = self.doc.clip(seq_id, track_id, params["clip_id"])
        new_start = s_to_ticks(float(params["start_s"]))
        to_track = params.get("to_track_id")
        main = MoveClip(sequence_id=seq_id, track_id=track_id, clip_id=clip.id,
                        start=new_start, to_track_id=to_track)
        # moving across tracks is a deliberate un-pairing, so never pair it
        partners = ([] if to_track or not self._linking(params)
                    else self._link_partners(seq_id, track_id, clip))
        if not partners:
            return self._commit(lambda: self.session.dispatch(main),
                                message="move")
        delta = new_start - clip.start
        ops = [main] + [MoveClip(sequence_id=seq_id, track_id=ptid,
                                 clip_id=pc.id, start=pc.start + delta)
                        for ptid, pc in partners]
        op = CompositeOp.build(ops)
        return self._commit(lambda: self.session.dispatch(op),
                            message="move (linked)")

    def _edit_set_track(self, params: dict) -> dict:
        seq_id = self._seq_id(params)
        flag = params.get("flag", "")
        op = SetTrackFlag(sequence_id=seq_id, track_id=params.get("track_id", ""),
                          flag=flag, value=bool(params.get("value")))
        word = "on" if params.get("value") else "off"
        return self._commit(lambda: self.session.dispatch(op),
                            message=f"track {flag} {word}")

    def _edit_set_transition(self, params: dict) -> dict:
        """Set (duration_s > 0) or clear (duration_s == 0) the transition
        leading from this clip into the next one on its track."""
        from ..export import XFADE_KINDS  # render library = source of truth
        seq_id = self._seq_id(params)
        track_id = params.get("track_id", "")
        clip_id = params.get("clip_id", "")
        try:
            track = self.doc.track(seq_id, track_id)
            clip = self.doc.clip(seq_id, track_id, clip_id)
        except LookupError as e:
            raise ServiceError(str(e)) from None
        if track.kind != "video":
            raise ServiceError("transitions are set on video clips (audio "
                               "crossfades follow the video boundary)")
        if clip is track.clips[-1]:
            raise ServiceError("a transition leads into the NEXT clip — "
                               "the last clip on the track has none")
        try:
            duration_s = float(params.get("duration_s", 0.5))
        except (TypeError, ValueError):
            raise ServiceError("duration_s must be a number") from None
        if duration_s < 0:
            raise ServiceError("duration_s must be >= 0")
        kind = params.get("kind", "fade")
        if duration_s > 0 and kind not in XFADE_KINDS:
            raise ServiceError(f"unknown transition kind {kind!r} — choose "
                               f"from {sorted(XFADE_KINDS)}")
        addr = {"sequence_id": seq_id, "track_id": track_id,
                "clip_id": clip_id, "name": "transition"}
        if duration_s == 0:
            if "transition" not in clip.properties:
                return {**self.state(), "message": "no transition to clear"}
            op = SetClipProperty(**addr, prop=None)
            return self._commit(lambda: self.session.dispatch(op),
                                message="transition cleared")
        op = SetClipProperty(**addr, prop={
            "value": {"kind": kind, "duration_s": duration_s},
            "keyframes": []})
        return self._commit(lambda: self.session.dispatch(op),
                            message=f"{kind} transition, {duration_s:g}s")

    def _edit_set_color(self, params: dict) -> dict:
        """Set a clip's color grade. Provided keys override the current grade;
        an all-neutral result removes the effect. One atomic changeset."""
        seq_id = self._seq_id(params)
        tid, cid = params.get("track_id", ""), params.get("clip_id", "")
        try:
            track = self.doc.track(seq_id, tid)
            clip = self.doc.clip(seq_id, tid, cid)
        except LookupError as e:
            raise ServiceError(str(e)) from None
        if track.kind != "video":
            raise ServiceError("color grades apply to video clips")
        existing = next((e for e in clip.effects if e.kind == "color"), None)
        values = clip_color_values(clip) or dict(COLOR_DEFAULTS)
        for k in COLOR_DEFAULTS:
            if params.get(k) is not None:
                try:
                    v = float(params[k])
                except (TypeError, ValueError):
                    raise ServiceError(f"{k} must be a number") from None
                lo, hi = COLOR_RANGES[k]
                values[k] = max(lo, min(hi, v))
        neutral = all(abs(values[k] - COLOR_DEFAULTS[k]) < 1e-6
                      for k in COLOR_DEFAULTS)
        ops = []
        if existing is not None:
            ops.append(RemoveEffect(sequence_id=seq_id, track_id=tid,
                                    clip_id=cid, effect_id=existing.id))
        if not neutral:
            eff = EffectInstance(id=new_id(), kind="color",
                                 properties={k: Property(value=values[k])
                                             for k in COLOR_DEFAULTS})
            ops.append(AddEffect(sequence_id=seq_id, track_id=tid, clip_id=cid,
                                 effect=eff.to_dict()))
        if not ops:
            return {**self.state(), "message": "no color grade to change"}
        op = ops[0] if len(ops) == 1 else CompositeOp.build(ops)
        msg = "color reset" if neutral else "color grade"
        return self._commit(lambda: self.session.dispatch(op), message=msg)

    def _edit_trim(self, params: dict) -> dict:
        seq_id = self._seq_id(params)
        track_id = params["track_id"]
        clip = self.doc.clip(seq_id, track_id, params["clip_id"])
        start = s_to_ticks(float(params.get("start_s", ticks_to_s(clip.start))))
        duration = s_to_ticks(float(params["duration_s"]))
        in_point = s_to_ticks(float(params.get("in_point_s",
                                               ticks_to_s(clip.in_point))))
        main = TrimClip(sequence_id=seq_id, track_id=track_id, clip_id=clip.id,
                        start=start, duration=duration, in_point=in_point)
        partners = (self._link_partners(seq_id, track_id, clip)
                    if self._linking(params) else [])
        if not partners:
            return self._commit(lambda: self.session.dispatch(main),
                                message="trim")
        # apply the same edge deltas to each partner so A/V stays in sync
        ds, dd, di = start - clip.start, duration - clip.duration, \
            in_point - clip.in_point
        ops = [main] + [TrimClip(sequence_id=seq_id, track_id=ptid, clip_id=pc.id,
                                 start=pc.start + ds, duration=pc.duration + dd,
                                 in_point=pc.in_point + di)
                        for ptid, pc in partners]
        op = CompositeOp.build(ops)
        return self._commit(lambda: self.session.dispatch(op),
                            message="trim (linked)")

    # ------------------------------------------------------- AI copilot
    def suggest(self) -> dict:
        """Proactive, model-free analysis → previewable changesets."""
        seq_id = self.doc.root_sequence_id
        if seq_id is None:
            return {**self.state(), "changesets": []}
        changes = analyze(self.doc, seq_id)
        self._pending = {c.id: c for c in changes}  # replace the proposal set
        return {**self.state(),
                "changesets": [c.to_dict() for c in changes]}

    def named_intent(self, name: str, params: dict | None = None) -> dict:
        """Run one specific intent by name (no LLM) → previewable changeset.
        This is how the shell invokes plugin-contributed intents/commands."""
        from ..ai.changeset import build_changeset
        from ..ai.intent import IntentError, resolve_intent
        from ..core.ops import CompositeOp
        seq_id = self.doc.root_sequence_id
        try:
            r = resolve_intent(self.doc, seq_id, name, params or {})
        except IntentError as e:
            raise ServiceError(str(e)) from None
        if r.op is None:
            return {**self.state(), "changeset": None, "message": r.description}
        op = r.op if isinstance(r.op, CompositeOp) else CompositeOp.build([r.op])
        cs = build_changeset(self.doc, seq_id, op, "intent", r.description,
                             {"intent": name, "params": params or {}})
        self._pending[cs.id] = cs
        return {**self.state(), "changeset": cs.to_dict()}

    def plugin_commands(self) -> list:
        from ..plugins.registry import REGISTRY
        return [c.to_dict() for c in REGISTRY.commands]

    def compile_intent(self, request: str) -> dict:
        """Natural-language request → a single previewable changeset."""
        request = (request or "").strip()
        if not request:
            raise ServiceError("empty request")
        if self.llm is None:
            raise ServiceError("no LLM configured — start the shell with a "
                               "provider, or use the model-free suggestions")
        seq_id = self.doc.root_sequence_id
        hint = self.memory.style_hint() if self.memory else ""
        try:
            cs = compile_request(self.doc, seq_id, request, self.llm, hint)
        except Exception as e:  # intent/provider errors are request-level
            raise ServiceError(str(e)) from None
        if cs is None:
            return {**self.state(), "changeset": None,
                    "message": "the copilot found nothing to change"}
        self._pending[cs.id] = cs
        return {**self.state(), "changeset": cs.to_dict()}

    def apply_changeset(self, changeset_id: str) -> dict:
        cs = self._pending.pop(changeset_id, None)
        if cs is None:
            raise ServiceError("changeset not found (already applied or stale)")
        state = self._commit(lambda: self.session.dispatch(cs.op),
                             message=f"applied: {cs.title}")
        if self.memory:
            self.memory.record(cs, accepted=True)
        return state

    def reject_changeset(self, changeset_id: str) -> dict:
        cs = self._pending.pop(changeset_id, None)
        if cs is None:
            raise ServiceError("changeset not found")
        if self.memory:
            self.memory.record(cs, accepted=False)
        return {**self.state(), "message": "dismissed"}

    # ------------------------------------------------------ render queue
    def _require_render(self) -> None:
        if self.render_queue is None or self.project_dir is None:
            raise ServiceError("rendering is unavailable in embedded mode")

    @staticmethod
    def _validate_render_params(preset, style) -> None:
        from ..export import PRESETS
        if preset is not None and preset not in PRESETS:
            raise ServiceError(f"unknown preset {preset!r}")
        if style not in ("none", "static", "karaoke"):
            raise ServiceError(f"unknown caption style {style!r}")

    def _window_ticks(self, params: dict, required: bool) -> list[int] | None:
        """Validated [t0, t1] tick window from t0_s/t1_s params, or None
        when optional and absent (= the whole sequence)."""
        if not required and params.get("t0_s") is None and params.get("t1_s") is None:
            return None
        try:
            t0 = s_to_ticks(float(params["t0_s"]))
            t1 = s_to_ticks(float(params["t1_s"]))
        except (KeyError, TypeError, ValueError):
            raise ServiceError("range needs t0_s and t1_s") from None
        seq = self.doc.sequences[self.doc.root_sequence_id]
        if not (0 <= t0 < t1 <= seq.duration()):
            raise ServiceError("clip range is outside the timeline")
        return [t0, t1]

    def start_render(self, params: dict) -> dict:
        self._require_render()
        preset = params.get("preset") or None
        style = params.get("captions") or "none"
        self._validate_render_params(preset, style)
        window = self._window_ticks(params, required=False)  # in→out export
        self._render_seq += 1
        span = "" if window is None else f"_{int(ticks_to_s(window[0]))}s"
        name = f"render_{self._render_seq:02d}{span}_{preset or 'source'}.mp4"
        out = self.project_dir / "renders" / name
        # snapshot under the server lock: edits after this never race the job
        job = self.render_queue.submit(
            self.doc.copy(), out,
            {"preset": preset, "captions": style,
             "denoise": bool(params.get("denoise")), "window": window},
            self.project_dir)
        return {**self.state(), "job": job.to_dict(),
                "message": f"rendering {name} in the background"}

    def jobs(self) -> dict:
        queue = self.render_queue
        return {"jobs": queue.snapshot() if queue else [],
                "renders": queue.counts() if queue else {"active": 0, "total": 0}}

    # ------------------------------------------------ clips (Opus workflow)
    def analyze_clips(self, params: dict) -> dict:
        """Score candidate short-form windows over the edited timeline —
        the pure half of the repurposer, fast enough for the UI."""
        from ..repurpose import build_candidates, select_candidates
        seq_id = self.doc.root_sequence_id
        words = build_transcript(self.doc, seq_id)
        if not words:
            raise ServiceError("clip analysis needs a transcript")
        try:
            min_s = float(params.get("min_s", 15))
            max_s = float(params.get("max_s", 60))
            count = max(1, min(int(params.get("count", 6)), 20))
        except (TypeError, ValueError):
            raise ServiceError("bad clip parameters") from None
        if not (0 < min_s < max_s):
            raise ServiceError("need 0 < min_s < max_s")
        cands = build_candidates(words, min_s=min_s, max_s=max_s)
        if not cands:
            return {**self.state(), "clips": [],
                    "message": f"no {min_s:.0f}–{max_s:.0f}s windows found — "
                               "the timeline may be too short"}
        query = str(params.get("query") or "")  # topic steering, model-free
        chosen = select_candidates(cands, count, query=query)
        clips = [{
            "t0_s": round(ticks_to_s(c.t0), 3),
            "t1_s": round(ticks_to_s(c.t1), 3),
            "duration_s": round(c.duration_s, 2),
            "score": c.score,
            # the model already scores 0-100 (see repurpose.VIRAL_WEIGHTS)
            "display_score": round(min(max(c.score, 0), 100)),
            "factors": c.factors,  # per-driver breakdown for the score card
            "title": c.title,
            "reasons": c.reasons,
            "text": c.text[:240],
        } for c in chosen]
        return {**self.state(), "clips": clips,
                "message": f"{len(clips)} clip candidate(s) found"}

    def export_clip(self, params: dict) -> dict:
        self._require_render()
        preset = params.get("preset") or "shorts"
        style = params.get("captions") or "karaoke"
        self._validate_render_params(preset, style)
        window = self._window_ticks(params, required=True)
        self._render_seq += 1
        name = (f"clip_{self._render_seq:02d}_"
                f"{int(ticks_to_s(window[0]))}s_{preset}.mp4")
        job = self.render_queue.submit(
            self.doc.copy(), self.project_dir / "renders" / name,
            {"preset": preset, "captions": style, "denoise": False,
             "window": window},
            self.project_dir)
        return {**self.state(), "job": job.to_dict(),
                "message": f"exporting {name} in the background"}

    # ------------------------------------------------------------ internal
    def _commit(self, action, message: str | None = None,
                note: str | None = None) -> dict:
        try:
            result = action()
        except OpError as e:
            raise ServiceError(str(e)) from None
        except (KeyError, LookupError) as e:
            raise ServiceError(f"missing target: {e}") from None
        state = self.state()
        if result is False and note:
            state["message"] = note
        elif message:
            state["message"] = message
        return state
