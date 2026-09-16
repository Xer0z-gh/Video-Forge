"""Shared fixtures for kernel tests."""

from videoforge.core.model import Asset, Clip, Document, Sequence, Track
from videoforge.core.timebase import s_to_ticks


def base_doc(clips=((0.0, 2.0), (2.0, 3.0), (6.0, 4.0))) -> Document:
    """One video track with clips at the given (start_s, duration_s) slots,
    all referencing a 60s asset."""
    doc = Document(id="doc1", name="t")
    doc.assets["asset1"] = Asset(id="asset1", kind="video", path="x.mp4",
                                 duration=s_to_ticks(60))
    track = Track(id="v1", kind="video", name="V1")
    doc.sequences["seq1"] = Sequence(id="seq1", name="Main", tracks=[track])
    doc.root_sequence_id = "seq1"
    for i, (start, dur) in enumerate(clips, 1):
        track.clips.append(Clip(id=f"c{i}", source={"type": "asset", "ref": "asset1"},
                                start=s_to_ticks(start), duration=s_to_ticks(dur)))
    return doc


def sans_rev(doc_dict: dict) -> dict:
    d = dict(doc_dict)
    d.pop("revision", None)
    return d
