"""Document model: assets, sequences, tracks, clips, keyframeable properties,
effects, nested compositions. Pure data + lookups — no media, UI, or AI
dependencies. JSON round-trip is the wire/persistence format."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

INTERPS = {"linear", "hold"}
TRACK_KINDS = {"video", "audio", "caption"}
SOURCE_TYPES = {"asset", "sequence", "generator"}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


# --------------------------------------------------------------- properties

@dataclass
class Keyframe:
    t: int              # clip-relative ticks
    value: Any
    interp: str = "linear"


def _numeric(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return True
    return (isinstance(v, list)
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v))


def _lerp(a: Any, b: Any, f: float) -> Any:
    if isinstance(a, list):
        return [x + (y - x) * f for x, y in zip(a, b)]
    return a + (b - a) * f


@dataclass
class Property:
    """A static value or a keyframe track — uniform for every animatable
    parameter on clips, effects, and (later) compositor nodes."""
    value: Any = None
    keyframes: list[Keyframe] = field(default_factory=list)  # sorted by t

    def value_at(self, t: int) -> Any:
        kfs = self.keyframes
        if not kfs:
            return self.value
        if t <= kfs[0].t:
            return kfs[0].value
        if t >= kfs[-1].t:
            return kfs[-1].value
        for a, b in zip(kfs, kfs[1:]):
            if a.t <= t < b.t:
                if a.interp == "hold" or not (_numeric(a.value) and _numeric(b.value)):
                    return a.value
                return _lerp(a.value, b.value, (t - a.t) / (b.t - a.t))
        return kfs[-1].value

    def to_dict(self) -> dict:
        return {"value": self.value,
                "keyframes": [{"t": k.t, "value": k.value, "interp": k.interp}
                              for k in self.keyframes]}

    @classmethod
    def from_dict(cls, d: dict) -> "Property":
        return cls(value=d.get("value"),
                   keyframes=[Keyframe(int(k["t"]),
                                       list(k["value"]) if isinstance(k["value"], list)
                                       else k["value"],
                                       k.get("interp", "linear"))
                              for k in d.get("keyframes", [])])


# ------------------------------------------------------------------- clips

@dataclass
class EffectInstance:
    id: str
    kind: str
    properties: dict[str, Property] = field(default_factory=dict)
    enabled: bool = True

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "enabled": self.enabled,
                "properties": {k: p.to_dict() for k, p in self.properties.items()}}

    @classmethod
    def from_dict(cls, d: dict) -> "EffectInstance":
        return cls(id=d["id"], kind=d["kind"], enabled=d.get("enabled", True),
                   properties={k: Property.from_dict(p)
                               for k, p in d.get("properties", {}).items()})


@dataclass
class Clip:
    id: str
    source: dict        # {"type": "asset"|"sequence"|"generator", "ref": str}
    start: int          # timeline ticks
    duration: int       # timeline ticks, > 0
    in_point: int = 0   # media ticks consumed before the clip begins
    speed: float = 1.0
    enabled: bool = True
    name: str = ""
    properties: dict[str, Property] = field(default_factory=dict)
    effects: list[EffectInstance] = field(default_factory=list)
    link_group: str | None = None   # A/V-linked clips share a group id

    @property
    def end(self) -> int:
        return self.start + self.duration

    def to_dict(self) -> dict:
        d = {"id": self.id, "source": dict(self.source), "start": self.start,
             "duration": self.duration, "in_point": self.in_point,
             "speed": self.speed, "enabled": self.enabled, "name": self.name,
             "properties": {k: p.to_dict() for k, p in self.properties.items()},
             "effects": [e.to_dict() for e in self.effects]}
        if self.link_group is not None:
            d["link_group"] = self.link_group
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Clip":
        return cls(id=d["id"], source=dict(d["source"]), start=int(d["start"]),
                   duration=int(d["duration"]), in_point=int(d.get("in_point", 0)),
                   speed=float(d.get("speed", 1.0)), enabled=d.get("enabled", True),
                   name=d.get("name", ""),
                   properties={k: Property.from_dict(p)
                               for k, p in d.get("properties", {}).items()},
                   effects=[EffectInstance.from_dict(e) for e in d.get("effects", [])],
                   link_group=d.get("link_group"))


# ------------------------------------------------------- tracks & sequences

@dataclass
class Track:
    id: str
    kind: str  # video | audio | caption
    name: str = ""
    clips: list[Clip] = field(default_factory=list)  # sorted by start, non-overlapping
    muted: bool = False
    locked: bool = False

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "name": self.name,
                "muted": self.muted, "locked": self.locked,
                "clips": [c.to_dict() for c in self.clips]}

    @classmethod
    def from_dict(cls, d: dict) -> "Track":
        return cls(id=d["id"], kind=d["kind"], name=d.get("name", ""),
                   muted=d.get("muted", False), locked=d.get("locked", False),
                   clips=[Clip.from_dict(c) for c in d.get("clips", [])])


@dataclass
class SequenceFormat:
    width: int = 1920
    height: int = 1080
    fps_num: int = 30
    fps_den: int = 1
    sample_rate: int = 48000

    def to_dict(self) -> dict:
        return {"width": self.width, "height": self.height, "fps_num": self.fps_num,
                "fps_den": self.fps_den, "sample_rate": self.sample_rate}

    @classmethod
    def from_dict(cls, d: dict) -> "SequenceFormat":
        return cls(**d)


@dataclass
class Sequence:
    id: str
    name: str
    format: SequenceFormat = field(default_factory=SequenceFormat)
    tracks: list[Track] = field(default_factory=list)

    def duration(self) -> int:
        return max((c.end for t in self.tracks for c in t.clips), default=0)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "format": self.format.to_dict(),
                "tracks": [t.to_dict() for t in self.tracks]}

    @classmethod
    def from_dict(cls, d: dict) -> "Sequence":
        return cls(id=d["id"], name=d.get("name", ""),
                   format=SequenceFormat.from_dict(d.get("format", {})),
                   tracks=[Track.from_dict(t) for t in d.get("tracks", [])])


# ------------------------------------------------------------------ assets

@dataclass
class Asset:
    id: str
    kind: str  # video | audio | image | generated
    path: str = ""
    duration: int = 0          # media ticks; 0 = still/unknown
    proxy_path: str | None = None
    meta: dict = field(default_factory=dict)  # e.g. {"words": [...]} transcripts

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "path": self.path,
                "duration": self.duration, "proxy_path": self.proxy_path,
                "meta": self.meta}

    @classmethod
    def from_dict(cls, d: dict) -> "Asset":
        return cls(id=d["id"], kind=d["kind"], path=d.get("path", ""),
                   duration=int(d.get("duration", 0)),
                   proxy_path=d.get("proxy_path"), meta=dict(d.get("meta", {})))


# ---------------------------------------------------------------- document

@dataclass
class Document:
    id: str = field(default_factory=new_id)
    name: str = "Untitled"
    assets: dict[str, Asset] = field(default_factory=dict)
    sequences: dict[str, Sequence] = field(default_factory=dict)
    root_sequence_id: str | None = None
    revision: int = 0

    # lookups -----------------------------------------------------------
    def sequence(self, seq_id: str) -> Sequence:
        try:
            return self.sequences[seq_id]
        except KeyError:
            raise LookupError(f"no sequence {seq_id!r}") from None

    def track(self, seq_id: str, track_id: str) -> Track:
        for t in self.sequence(seq_id).tracks:
            if t.id == track_id:
                return t
        raise LookupError(f"no track {track_id!r} in sequence {seq_id!r}")

    def clip(self, seq_id: str, track_id: str, clip_id: str) -> Clip:
        for c in self.track(seq_id, track_id).clips:
            if c.id == clip_id:
                return c
        raise LookupError(f"no clip {clip_id!r} on track {track_id!r}")

    # referential integrity ----------------------------------------------
    def sequences_reachable_from(self, seq_id: str) -> set[str]:
        """Sequence ids reachable through nested-composition clips."""
        seen: set[str] = set()
        stack = [seq_id]
        while stack:
            sid = stack.pop()
            if sid in seen or sid not in self.sequences:
                continue
            seen.add(sid)
            for track in self.sequences[sid].tracks:
                for clip in track.clips:
                    if clip.source.get("type") == "sequence":
                        stack.append(clip.source["ref"])
        return seen

    def _source_refs(self, source_type: str):
        for seq in self.sequences.values():
            for track in seq.tracks:
                for clip in track.clips:
                    if clip.source.get("type") == source_type:
                        yield clip.source["ref"]

    def asset_referenced(self, asset_id: str) -> bool:
        return asset_id in set(self._source_refs("asset"))

    def sequence_referenced(self, seq_id: str) -> bool:
        return seq_id in set(self._source_refs("sequence"))

    # persistence ---------------------------------------------------------
    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "revision": self.revision,
                "root_sequence_id": self.root_sequence_id,
                "assets": {k: a.to_dict() for k, a in self.assets.items()},
                "sequences": {k: s.to_dict() for k, s in self.sequences.items()}}

    @classmethod
    def from_dict(cls, d: dict) -> "Document":
        return cls(id=d["id"], name=d.get("name", "Untitled"),
                   revision=int(d.get("revision", 0)),
                   root_sequence_id=d.get("root_sequence_id"),
                   assets={k: Asset.from_dict(a) for k, a in d.get("assets", {}).items()},
                   sequences={k: Sequence.from_dict(s)
                              for k, s in d.get("sequences", {}).items()})

    def copy(self) -> "Document":
        return Document.from_dict(self.to_dict())
