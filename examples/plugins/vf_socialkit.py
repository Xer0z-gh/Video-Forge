"""vf-socialkit — an example VideoForge plugin.

Ships as a standalone module (outside the videoforge package) and adds a
kernel op, a copilot intent, an export preset, and a shell command purely
through the Extension SDK — no core files are touched.

Install-style usage:
    VIDEOFORGE_PLUGINS=vf_socialkit forge serve projects/talk
or register it programmatically:
    from videoforge.plugins import load_plugins
    import vf_socialkit
    load_plugins(modules=[vf_socialkit])
"""

from __future__ import annotations

from videoforge.ai.intent import IntentError
from videoforge.core.edits import cut_spans
from videoforge.core.ops import Op, OpError
from videoforge.core.transcript import build_transcript, merge_spans
from videoforge.export import LOUDNORM_VIDEO
from videoforge.plugins import ExtensionRegistry

VIDEOFORGE_PLUGIN = {"name": "vf-socialkit", "version": "1.0", "api": 1}


# --- a new first-class kernel op (invertible, validating) ---------------
class SetClipName(Op):
    kind = "set_clip_name"

    def apply(self, doc):
        p = self.payload
        try:
            clip = doc.clip(p["sequence_id"], p["track_id"], p["clip_id"])
        except LookupError as e:
            raise OpError(str(e)) from None
        old = clip.name
        clip.name = str(p["name"])
        return SetClipName(sequence_id=p["sequence_id"], track_id=p["track_id"],
                           clip_id=p["clip_id"], name=old)


# --- a new copilot intent, built on the kernel's public edit builders ---
def _norm(t: str) -> str:
    return t.strip().strip(".,!?;:\"'").lower()


def remove_word(doc, seq_id, params):
    """Cut every occurrence of a specific word from the timeline."""
    target = _norm(str(params.get("word", "")))
    if not target:
        raise IntentError("remove_word needs a 'word'")
    words = build_transcript(doc, seq_id)
    spans = [(w.start, w.end) for w in words if _norm(w.text) == target]
    if not spans:
        return None, f"no occurrences of {target!r}"
    op = cut_spans(doc, seq_id, merge_spans(spans))
    return op, f"remove {len(spans)} occurrence(s) of {target!r}"


# --- the register hook the loader calls ---------------------------------
def register(reg: ExtensionRegistry) -> None:
    reg.add_op(SetClipName)
    reg.add_intent(
        "remove_word",
        "Cut every occurrence of a specific spoken word. params: word (string).",
        remove_word)
    reg.add_preset("square", {"width": 1080, "height": 1080, "fit": "pad",
                              "loudnorm": LOUDNORM_VIDEO})
    reg.add_command("remove_word", "Remove a word everywhere", "intent",
                    "remove_word")
