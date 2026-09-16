"""EditSession: dispatch/undo/redo over a document, with journaling.

Undo and redo are themselves journaled operations, so `snapshot + replay`
always reconstructs the exact document — history is complete, including
the user's (or the AI's) reversals."""

from __future__ import annotations

from pathlib import Path

from .journal import Journal
from .model import Document
from .ops import Op, op_from_dict

SNAPSHOT_EVERY = 100  # ops between automatic snapshots


class EditSession:
    def __init__(self, doc: Document, journal: Journal | None = None):
        self.doc = doc
        self.journal = journal
        self.undo_stack: list[Op] = []
        self.redo_stack: list[Op] = []
        self._since_snapshot = 0

    # persistence ---------------------------------------------------------
    @classmethod
    def create(cls, doc: Document, directory: Path) -> "EditSession":
        journal = Journal(directory)
        journal.write_snapshot(doc)
        return cls(doc, journal)

    @classmethod
    def open(cls, directory: Path) -> "EditSession":
        journal = Journal(directory)
        snapshot, entries = journal.load()
        if snapshot is None:
            raise FileNotFoundError(f"no kernel snapshot in {directory}")
        doc = Document.from_dict(snapshot["document"])
        doc.revision = int(snapshot["revision"])
        session = cls(doc, journal)
        for entry in entries:
            replay_inverse = None
            if entry["rev"] > doc.revision:
                replay_inverse = op_from_dict(entry["op"]).apply(doc)
                doc.revision = entry["rev"]
            # linear-history undo survives restarts: every entry's inverse
            # lands on the stack (a past undo's inverse is its redo). Prefer
            # the journaled inverse — it exists even for entries already
            # folded into the snapshot.
            inv_dict = entry.get("inv")
            if inv_dict is not None:
                session.undo_stack.append(op_from_dict(inv_dict))
            elif replay_inverse is not None:
                session.undo_stack.append(replay_inverse)
            else:
                # unknown history below this point (pre-inverse journal
                # format) — undo cannot safely reach past it
                session.undo_stack.clear()
        return session

    def checkpoint(self) -> None:
        if self.journal:
            self.journal.write_snapshot(self.doc)
            self._since_snapshot = 0

    # editing --------------------------------------------------------------
    def dispatch(self, op: Op) -> Op:
        """Apply an operation (human, script, or AI changeset). Returns the
        inverse. Raises OpError leaving the document untouched."""
        inverse = op.apply(self.doc)
        self._record(op, inverse)
        self.undo_stack.append(inverse)
        self.redo_stack.clear()
        return inverse

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        inverse = self.undo_stack.pop()
        redo = inverse.apply(self.doc)
        self._record(inverse, redo)
        self.redo_stack.append(redo)
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        op = self.redo_stack.pop()
        inverse = op.apply(self.doc)
        self._record(op, inverse)
        self.undo_stack.append(inverse)
        return True

    # internals -------------------------------------------------------------
    def _record(self, op: Op, inverse: Op) -> None:
        self.doc.revision += 1
        if self.journal:
            self.journal.append(self.doc.revision, op.to_dict(),
                                inverse.to_dict())
            self._since_snapshot += 1
            if self._since_snapshot >= SNAPSHOT_EVERY:
                self.checkpoint()
