"""Style memory — the substrate for learning a user's editing style.

Every accepted or rejected changeset is a labeled example. We record them
to an append-only JSONL and summarize into a hint the intent compiler can
feed back to the model ("this editor accepts filler removal but rejects
aggressive silence tightening"). S5 captures and summarizes; richer
personalization builds on this log later."""

from __future__ import annotations

import json
import time
from pathlib import Path

from .changeset import Changeset


class StyleMemory:
    def __init__(self, path: Path):
        self.path = Path(path)

    def record(self, changeset: Changeset, accepted: bool) -> None:
        entry = {
            "ts": time.time(),
            "kind": changeset.kind,
            "title": changeset.title,
            "source": changeset.source,
            "accepted": bool(accepted),
            "duration_delta_s": round(
                changeset.preview["before"]["duration_s"]
                - changeset.preview["after"]["duration_s"], 3),
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return out

    def _tally(self) -> dict[str, dict[str, int]]:
        tally: dict[str, dict[str, int]] = {}
        for e in self.entries():
            key = (e.get("source", {}).get("detector")
                   or e.get("source", {}).get("intents") and "intent"
                   or e.get("kind", "unknown"))
            if isinstance(key, list):
                key = "intent"
            bucket = tally.setdefault(str(key), {"accepted": 0, "rejected": 0})
            bucket["accepted" if e.get("accepted") else "rejected"] += 1
        return tally

    def summary(self) -> dict:
        return {"total": len(self.entries()), "by_source": self._tally()}

    def style_hint(self) -> str:
        """A short natural-language hint for the intent-compiler prompt."""
        parts = []
        for source, t in self._tally().items():
            total = t["accepted"] + t["rejected"]
            if total < 2:
                continue
            rate = t["accepted"] / total
            if rate >= 0.8:
                parts.append(f"usually accepts '{source}' edits")
            elif rate <= 0.2:
                parts.append(f"usually rejects '{source}' edits")
        return "; ".join(parts)
