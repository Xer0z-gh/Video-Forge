"""Typed, invertible operations — the kernel's only mutation path.

Rules that everything downstream (undo, journal replay, collaboration,
AI changesets) depends on:

1. apply(doc) validates BEFORE mutating and returns the inverse op.
2. Ops are deterministic pure functions of (document, payload): all ids
   and values are chosen when the op is BUILT, never inside apply.
3. Payloads are JSON-serializable — the journal stores ops verbatim.
"""

from __future__ import annotations


from .model import (INTERPS, TRACK_KINDS, Asset, Clip, Document, EffectInstance,
                    Keyframe, Property, Sequence, Track)


class OpError(RuntimeError):
    pass


class Op:
    kind = ""

    def __init__(self, **payload):
        self.payload = payload

    def apply(self, doc: Document) -> "Op":
        raise NotImplementedError

    def to_dict(self) -> dict:
        return {"kind": self.kind, "payload": self.payload}

    def __repr__(self):
        return f"<{self.kind} {self.payload}>"


# ------------------------------------------------------------------ helpers

def _ensure_unlocked(track: Track) -> None:
    if track.locked:
        raise OpError(f"track {track.id!r} is locked")


def _clip(doc, p) -> Clip:
    try:
        track = doc.track(p["sequence_id"], p["track_id"])
        _ensure_unlocked(track)  # every clip mutation respects track locks
        for c in track.clips:
            if c.id == p["clip_id"]:
                return c
        raise OpError(f"no clip {p['clip_id']!r} on track {p['track_id']!r}")
    except LookupError as e:
        raise OpError(str(e)) from None


def _track(doc, seq_id, track_id) -> Track:
    try:
        return doc.track(seq_id, track_id)
    except LookupError as e:
        raise OpError(str(e)) from None


def _check_free(track: Track, start: int, end: int, ignore_id: str | None = None):
    for c in track.clips:
        if c.id == ignore_id:
            continue
        if c.start < end and start < c.end:
            raise OpError(f"range [{start},{end}) overlaps clip {c.id!r} "
                          f"[{c.start},{c.end}) on track {track.id!r}")


def _insert_sorted(track: Track, clip: Clip):
    track.clips.append(clip)
    track.clips.sort(key=lambda c: c.start)


def _validate_source(doc: Document, host_seq_id: str, source: dict):
    stype, ref = source.get("type"), source.get("ref")
    if stype == "asset":
        if ref not in doc.assets:
            raise OpError(f"clip references missing asset {ref!r}")
    elif stype == "sequence":
        if ref not in doc.sequences:
            raise OpError(f"clip references missing sequence {ref!r}")
        if ref == host_seq_id or host_seq_id in doc.sequences_reachable_from(ref):
            raise OpError("nested composition would create a cycle")
    elif stype != "generator":
        raise OpError(f"unknown clip source type {stype!r}")


def _validate_clip_payload(clip: Clip):
    if clip.duration <= 0:
        raise OpError("clip duration must be > 0")
    if clip.start < 0 or clip.in_point < 0:
        raise OpError("clip start/in_point must be >= 0")
    if clip.speed <= 0:
        raise OpError("clip speed must be > 0")


# ----------------------------------------------------------- asset/sequence

class AddAsset(Op):
    kind = "add_asset"

    def apply(self, doc):
        asset = Asset.from_dict(self.payload["asset"])
        if asset.id in doc.assets:
            raise OpError(f"asset {asset.id!r} already exists")
        doc.assets[asset.id] = asset
        return RemoveAsset(asset_id=asset.id)


class RemoveAsset(Op):
    kind = "remove_asset"

    def apply(self, doc):
        aid = self.payload["asset_id"]
        if aid not in doc.assets:
            raise OpError(f"no asset {aid!r}")
        if doc.asset_referenced(aid):
            raise OpError(f"asset {aid!r} is referenced by clips")
        asset = doc.assets.pop(aid)
        return AddAsset(asset=asset.to_dict())


class AddSequence(Op):
    kind = "add_sequence"

    def apply(self, doc):
        seq = Sequence.from_dict(self.payload["sequence"])
        if seq.id in doc.sequences:
            raise OpError(f"sequence {seq.id!r} already exists")
        for t in seq.tracks:
            if t.kind not in TRACK_KINDS:
                raise OpError(f"bad track kind {t.kind!r}")
        old_root = doc.root_sequence_id
        doc.sequences[seq.id] = seq
        if self.payload.get("set_root") or old_root is None:
            doc.root_sequence_id = seq.id
            # invertibility: the inverse must put the OLD root back, and the
            # root-removal guard must not block it (restore_root authorizes it)
            return RemoveSequence(sequence_id=seq.id, restore_root=old_root)
        return RemoveSequence(sequence_id=seq.id)


class RemoveSequence(Op):
    kind = "remove_sequence"

    def apply(self, doc):
        p = self.payload
        sid = p["sequence_id"]
        if sid not in doc.sequences:
            raise OpError(f"no sequence {sid!r}")
        if doc.sequence_referenced(sid):
            raise OpError(f"sequence {sid!r} is nested inside other sequences")
        has_restore = "restore_root" in p
        if has_restore:
            restore = p["restore_root"]
            if restore is not None and restore not in doc.sequences:
                raise OpError(f"restore_root {restore!r} does not exist")
        elif sid == doc.root_sequence_id and len(doc.sequences) > 1:
            raise OpError("cannot remove the root sequence")
        seq = doc.sequences.pop(sid)
        was_root = doc.root_sequence_id == sid
        if was_root:
            doc.root_sequence_id = p.get("restore_root")
        return AddSequence(sequence=seq.to_dict(), set_root=was_root)


class AddTrack(Op):
    kind = "add_track"

    def apply(self, doc):
        p = self.payload
        seq = doc.sequences.get(p["sequence_id"])
        if seq is None:
            raise OpError(f"no sequence {p['sequence_id']!r}")
        track = Track.from_dict(p["track"])
        if track.kind not in TRACK_KINDS:
            raise OpError(f"bad track kind {track.kind!r}")
        if any(t.id == track.id for t in seq.tracks):
            raise OpError(f"track {track.id!r} already exists")
        index = p.get("index")
        if index is None:
            seq.tracks.append(track)
        else:
            seq.tracks.insert(index, track)
        return RemoveTrack(sequence_id=seq.id, track_id=track.id)


class RemoveTrack(Op):
    kind = "remove_track"

    def apply(self, doc):
        p = self.payload
        seq = doc.sequences.get(p["sequence_id"])
        if seq is None:
            raise OpError(f"no sequence {p['sequence_id']!r}")
        for i, t in enumerate(seq.tracks):
            if t.id == p["track_id"]:
                seq.tracks.pop(i)
                return AddTrack(sequence_id=seq.id, track=t.to_dict(), index=i)
        raise OpError(f"no track {p['track_id']!r}")


# ------------------------------------------------------------------- clips

class InsertClip(Op):
    kind = "insert_clip"

    def apply(self, doc):
        p = self.payload
        track = _track(doc, p["sequence_id"], p["track_id"])
        _ensure_unlocked(track)
        clip = Clip.from_dict(p["clip"])
        _validate_clip_payload(clip)
        _validate_source(doc, p["sequence_id"], clip.source)
        if any(c.id == clip.id for t in doc.sequence(p["sequence_id"]).tracks
               for c in t.clips):
            raise OpError(f"clip id {clip.id!r} already exists in sequence")
        _check_free(track, clip.start, clip.end)
        _insert_sorted(track, clip)
        return RemoveClip(sequence_id=p["sequence_id"], track_id=p["track_id"],
                          clip_id=clip.id)


class RemoveClip(Op):
    kind = "remove_clip"

    def apply(self, doc):
        p = self.payload
        track = _track(doc, p["sequence_id"], p["track_id"])
        _ensure_unlocked(track)
        for i, c in enumerate(track.clips):
            if c.id == p["clip_id"]:
                track.clips.pop(i)
                return InsertClip(sequence_id=p["sequence_id"],
                                  track_id=p["track_id"], clip=c.to_dict())
        raise OpError(f"no clip {p['clip_id']!r} on track {p['track_id']!r}")


class MoveClip(Op):
    kind = "move_clip"

    def apply(self, doc):
        p = self.payload
        src_track = _track(doc, p["sequence_id"], p["track_id"])
        clip = _clip(doc, p)
        dst_id = p.get("to_track_id") or p["track_id"]
        dst_track = _track(doc, p["sequence_id"], dst_id)
        _ensure_unlocked(dst_track)
        new_start = int(p["start"])
        if new_start < 0:
            raise OpError("clip start must be >= 0")
        if dst_track.kind != src_track.kind:
            raise OpError(f"cannot move {src_track.kind} clip to {dst_track.kind} track")
        ignore = clip.id if dst_track.id == src_track.id else None
        _check_free(dst_track, new_start, new_start + clip.duration, ignore_id=ignore)
        old_start, old_track = clip.start, src_track.id
        src_track.clips.remove(clip)
        clip.start = new_start
        _insert_sorted(dst_track, clip)
        return MoveClip(sequence_id=p["sequence_id"], track_id=dst_track.id,
                        clip_id=clip.id, start=old_start, to_track_id=old_track)


class TrimClip(Op):
    kind = "trim_clip"

    def apply(self, doc):
        p = self.payload
        track = _track(doc, p["sequence_id"], p["track_id"])
        clip = _clip(doc, p)
        start, duration = int(p["start"]), int(p["duration"])
        in_point = int(p.get("in_point", clip.in_point))
        if duration <= 0 or start < 0 or in_point < 0:
            raise OpError("invalid trim geometry")
        _check_free(track, start, start + duration, ignore_id=clip.id)
        inverse = TrimClip(sequence_id=p["sequence_id"], track_id=p["track_id"],
                           clip_id=clip.id, start=clip.start,
                           duration=clip.duration, in_point=clip.in_point)
        clip.start, clip.duration, clip.in_point = start, duration, in_point
        track.clips.sort(key=lambda c: c.start)
        return inverse


class SplitClip(Op):
    kind = "split_clip"

    def apply(self, doc):
        p = self.payload
        track = _track(doc, p["sequence_id"], p["track_id"])
        clip = _clip(doc, p)
        at, new_id_ = int(p["at"]), p["new_clip_id"]
        if not (clip.start < at < clip.end):
            raise OpError(f"split point {at} outside clip ({clip.start},{clip.end})")
        if any(c.id == new_id_ for t in doc.sequence(p["sequence_id"]).tracks
               for c in t.clips):
            raise OpError(f"clip id {new_id_!r} already exists")
        original = clip.to_dict()
        offset = at - clip.start  # clip-relative ticks

        right = Clip.from_dict(original)
        right.id = new_id_
        right.start = at
        right.duration = clip.end - at
        right.in_point = clip.in_point + round(offset * clip.speed)
        for prop in right.properties.values():
            prop.keyframes = [Keyframe(k.t - offset, k.value, k.interp)
                              for k in prop.keyframes if k.t >= offset]
        for eff in right.effects:
            for prop in eff.properties.values():
                prop.keyframes = [Keyframe(k.t - offset, k.value, k.interp)
                                  for k in prop.keyframes if k.t >= offset]

        clip.duration = offset
        for prop in clip.properties.values():
            prop.keyframes = [k for k in prop.keyframes if k.t < offset]
        for eff in clip.effects:
            for prop in eff.properties.values():
                prop.keyframes = [k for k in prop.keyframes if k.t < offset]

        _insert_sorted(track, right)
        addr = {"sequence_id": p["sequence_id"], "track_id": p["track_id"]}
        return CompositeOp.build([
            RemoveClip(**addr, clip_id=new_id_),
            RemoveClip(**addr, clip_id=clip.id),
            InsertClip(**addr, clip=original),
        ])


# -------------------------------------------------- properties & keyframes

class SetClipProperty(Op):
    """Set (prop != None) or remove (prop == None) a whole Property."""
    kind = "set_clip_property"

    def apply(self, doc):
        p = self.payload
        clip = _clip(doc, p)
        name = p["name"]
        old = clip.properties.get(name)
        old_dict = old.to_dict() if old is not None else None
        if p.get("prop") is None:
            if old is None:
                raise OpError(f"clip has no property {name!r}")
            del clip.properties[name]
        else:
            clip.properties[name] = Property.from_dict(p["prop"])
        return SetClipProperty(sequence_id=p["sequence_id"], track_id=p["track_id"],
                               clip_id=p["clip_id"], name=name, prop=old_dict)


class SetKeyframe(Op):
    kind = "set_keyframe"

    def apply(self, doc):
        p = self.payload
        clip = _clip(doc, p)
        name, t = p["name"], int(p["t"])
        interp = p.get("interp", "linear")
        if interp not in INTERPS:
            raise OpError(f"unknown interpolation {interp!r}")
        if t < 0:
            raise OpError("keyframe time must be >= 0")
        addr = {"sequence_id": p["sequence_id"], "track_id": p["track_id"],
                "clip_id": p["clip_id"], "name": name}
        prop = clip.properties.get(name)
        if prop is None:
            clip.properties[name] = Property(
                keyframes=[Keyframe(t, p["value"], interp)])
            return SetClipProperty(**{k: addr[k] for k in
                                      ("sequence_id", "track_id", "clip_id", "name")},
                                   prop=None)
        for k in prop.keyframes:
            if k.t == t:
                inverse = SetKeyframe(**addr, t=t, value=k.value, interp=k.interp)
                k.value, k.interp = p["value"], interp
                return inverse
        prop.keyframes.append(Keyframe(t, p["value"], interp))
        prop.keyframes.sort(key=lambda k: k.t)
        return RemoveKeyframe(**addr, t=t)


class RemoveKeyframe(Op):
    kind = "remove_keyframe"

    def apply(self, doc):
        p = self.payload
        clip = _clip(doc, p)
        prop = clip.properties.get(p["name"])
        if prop is None:
            raise OpError(f"clip has no property {p['name']!r}")
        for i, k in enumerate(prop.keyframes):
            if k.t == int(p["t"]):
                prop.keyframes.pop(i)
                return SetKeyframe(sequence_id=p["sequence_id"],
                                   track_id=p["track_id"], clip_id=p["clip_id"],
                                   name=p["name"], t=k.t, value=k.value,
                                   interp=k.interp)
        raise OpError(f"no keyframe at t={p['t']} on {p['name']!r}")


class SetTrackFlag(Op):
    """Mute or lock a track — timeline metadata every NLE needs. Muted
    tracks are skipped by export planning; locked tracks reject clip
    mutations (enforced kernel-wide via _ensure_unlocked)."""
    kind = "set_track_flag"

    FLAGS = ("muted", "locked")

    def apply(self, doc):
        p = self.payload
        flag = p["flag"]
        if flag not in self.FLAGS:
            raise OpError(f"unknown track flag {flag!r}; choose from {self.FLAGS}")
        track = _track(doc, p["sequence_id"], p["track_id"])
        old = getattr(track, flag)
        setattr(track, flag, bool(p["value"]))
        return SetTrackFlag(sequence_id=p["sequence_id"], track_id=p["track_id"],
                            flag=flag, value=old)


class SetClipLink(Op):
    """Set (or clear, value=None) a clip's A/V link group. Linked clips are
    edited together by the shell; the group id is what ties them."""
    kind = "set_clip_link"

    def apply(self, doc):
        p = self.payload
        clip = _clip(doc, p)
        old = clip.link_group
        clip.link_group = p["value"]
        return SetClipLink(sequence_id=p["sequence_id"], track_id=p["track_id"],
                           clip_id=p["clip_id"], value=old)


# ----------------------------------------------------------------- effects

class AddEffect(Op):
    kind = "add_effect"

    def apply(self, doc):
        p = self.payload
        clip = _clip(doc, p)
        eff = EffectInstance.from_dict(p["effect"])
        if any(e.id == eff.id for e in clip.effects):
            raise OpError(f"effect {eff.id!r} already on clip")
        index = p.get("index")
        if index is None:
            clip.effects.append(eff)
        else:
            clip.effects.insert(index, eff)
        return RemoveEffect(sequence_id=p["sequence_id"], track_id=p["track_id"],
                            clip_id=p["clip_id"], effect_id=eff.id)


class RemoveEffect(Op):
    kind = "remove_effect"

    def apply(self, doc):
        p = self.payload
        clip = _clip(doc, p)
        for i, e in enumerate(clip.effects):
            if e.id == p["effect_id"]:
                clip.effects.pop(i)
                return AddEffect(sequence_id=p["sequence_id"],
                                 track_id=p["track_id"], clip_id=p["clip_id"],
                                 effect=e.to_dict(), index=i)
        raise OpError(f"no effect {p['effect_id']!r} on clip")


# --------------------------------------------------------------- composite

class CompositeOp(Op):
    """Atomic bundle of ops — an AI changeset, a ripple edit, a macro.
    Applies all-or-nothing: a mid-way failure rolls back applied children."""
    kind = "composite"

    @classmethod
    def build(cls, ops: list[Op]) -> "CompositeOp":
        return cls(ops=[o.to_dict() for o in ops])

    def apply(self, doc):
        children = [op_from_dict(d) for d in self.payload["ops"]]
        applied: list[Op] = []
        try:
            for child in children:
                applied.append(child.apply(doc))
        except OpError:
            for inv in reversed(applied):
                inv.apply(doc)
            raise
        return CompositeOp(ops=[inv.to_dict() for inv in reversed(applied)])

    def __len__(self):
        return len(self.payload["ops"])


# ---------------------------------------------------------------- registry

REGISTRY: dict[str, type[Op]] = {cls.kind: cls for cls in [
    AddAsset, RemoveAsset, AddSequence, RemoveSequence, AddTrack, RemoveTrack,
    InsertClip, RemoveClip, MoveClip, TrimClip, SplitClip,
    SetClipProperty, SetKeyframe, RemoveKeyframe, SetTrackFlag, SetClipLink,
    AddEffect, RemoveEffect, CompositeOp,
]}


def register_op(cls: type[Op]) -> None:
    """Register an operation type (used by the plugin SDK). The op must
    keep the kernel contract: apply() validates then mutates, and returns
    a valid inverse."""
    if not (isinstance(cls, type) and issubclass(cls, Op)):
        raise OpError(f"{cls!r} is not an Op subclass")
    if not cls.kind:
        raise OpError("op class must define a non-empty `kind`")
    if cls.kind in REGISTRY and REGISTRY[cls.kind] is not cls:
        raise OpError(f"op kind {cls.kind!r} is already registered")
    REGISTRY[cls.kind] = cls


def op_from_dict(d: dict) -> Op:
    try:
        cls = REGISTRY[d["kind"]]
    except KeyError:
        raise OpError(f"unknown op kind {d.get('kind')!r}") from None
    return cls(**d["payload"])
