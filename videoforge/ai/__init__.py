"""The AI copilot: intent compiler + proactive suggestions, all expressed
as previewable op-changesets (docs/VISION.md).

The AI is a peer client of the kernel. It never mutates the document
directly and never emits raw operations — it selects from a fixed
vocabulary of INTENTS, and the kernel's deterministic edit builders turn
those into validated ops. Every AI contribution is therefore a
reviewable, atomic, undoable changeset.
"""

from .changeset import Changeset, build_changeset
from .intent import INTENTS, IntentError, compile_request, resolve_intent
from .memory import StyleMemory
from .suggest import analyze

__all__ = ["Changeset", "build_changeset", "INTENTS", "IntentError",
           "compile_request", "resolve_intent", "StyleMemory", "analyze"]
