"""VideoForge document kernel: the suite's foundation.

A project is a Document. Every edit is a typed, invertible Operation.
Operations are journaled for undo/redo, version history, crash recovery,
and (later) collaboration. See docs/VISION.md.
"""

from .model import (Asset, Clip, Document, EffectInstance, Keyframe, Property,
                    Sequence, SequenceFormat, Track, new_id)
from .ops import Op, OpError, op_from_dict
from .session import EditSession
from .timebase import TPS, frame_ticks, s_to_ticks, ticks_to_s

__all__ = [
    "Asset", "Clip", "Document", "EffectInstance", "Keyframe", "Property",
    "Sequence", "SequenceFormat", "Track", "new_id",
    "Op", "OpError", "op_from_dict", "EditSession",
    "TPS", "frame_ticks", "s_to_ticks", "ticks_to_s",
]
