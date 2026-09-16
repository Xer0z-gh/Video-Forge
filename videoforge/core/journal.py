"""Append-only operation journal + snapshots.

The journal is the project's complete history: autosave, crash recovery,
and version reconstruction all fall out of `snapshot + replay`. A crash
loses at most the operation in flight; a torn final line is tolerated."""

from __future__ import annotations

import json
import time
from pathlib import Path

from .model import Document

JOURNAL_FILE = "journal.jsonl"
SNAPSHOT_FILE = "snapshot.json"


class Journal:
    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.dir / JOURNAL_FILE
        self.snapshot_path = self.dir / SNAPSHOT_FILE

    def append(self, rev: int, op_dict: dict, inv_dict: dict | None = None) -> None:
        # the inverse rides along so a reopened session can rebuild its undo
        # stack for ALL history, not just entries newer than the snapshot
        entry = {"rev": rev, "ts": time.time(), "op": op_dict, "inv": inv_dict}
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
            f.flush()

    def write_snapshot(self, doc: Document) -> None:
        tmp = self.snapshot_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"revision": doc.revision,
                                   "document": doc.to_dict()}),
                       encoding="utf-8")
        tmp.replace(self.snapshot_path)

    def load(self) -> tuple[dict | None, list[dict]]:
        """Return (snapshot | None, journal entries). Malformed trailing
        lines (torn write during a crash) are dropped."""
        snapshot = None
        if self.snapshot_path.exists():
            snapshot = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        entries: list[dict] = []
        if self.log_path.exists():
            for line in self.log_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    break  # torn tail — everything before it is intact
        return snapshot, entries
