"""Background render queue for the shell.

Each job renders a SNAPSHOT of the document taken at submit time, so the
editor stays fully usable while ffmpeg runs — continued edits can never
race an in-flight render. The runner is injectable for tests."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..core.model import Document, new_id


def _default_runner(job: "RenderJob", doc: Document,
                    project_dir: Path) -> dict:
    from ..export import plan_transitions, render_cuts, write_captions
    out = Path(job.output)
    params = job.params
    window = params.get("window")  # [t0, t1] ticks — per-clip exports
    win = (int(window[0]), int(window[1])) if window else None
    cap = None
    style = params.get("captions") or "none"
    if style != "none":
        portrait = params.get("preset") in ("shorts", "reels", "tiktok")
        transitions = plan_transitions(doc, doc.root_sequence_id, win)
        cap = write_captions(doc, doc.root_sequence_id, out.parent,
                             orientation="portrait" if portrait else "landscape",
                             style=style, window=win, transitions=transitions,
                             filename=out.stem + ".ass")
    return render_cuts(doc, out, preset=params.get("preset"), window=win,
                       captions=cap, denoise=bool(params.get("denoise")),
                       base_dir=project_dir, log=job.log.append)


@dataclass
class RenderJob:
    id: str
    output: str
    params: dict
    status: str = "queued"        # queued | running | done | failed
    log: list[str] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None
    created: float = field(default_factory=time.time)
    finished: float | None = None

    def to_dict(self) -> dict:
        return {"id": self.id, "output": self.output, "params": self.params,
                "status": self.status, "log": self.log[-8:],
                "result": self.result, "error": self.error}


class RenderQueue:
    def __init__(self, runner=None):
        self.runner = runner or _default_runner
        self.jobs: dict[str, RenderJob] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()

    def submit(self, doc_snapshot: Document, output: Path, params: dict,
               project_dir: Path) -> RenderJob:
        job = RenderJob(id=new_id(), output=str(output), params=dict(params))
        with self._lock:
            self.jobs[job.id] = job
            self._order.append(job.id)
        thread = threading.Thread(
            target=self._run, args=(job, doc_snapshot, project_dir),
            daemon=True, name=f"render-{job.id}")
        thread.start()
        return job

    def _run(self, job: RenderJob, doc: Document, project_dir: Path) -> None:
        job.status = "running"
        try:
            job.result = self.runner(job, doc, project_dir)
            job.status = "done"
        except Exception as e:  # a failed render must never kill the shell
            job.error = str(e)
            job.status = "failed"
        finally:
            job.finished = time.time()

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [self.jobs[jid].to_dict() for jid in reversed(self._order)]

    def counts(self) -> dict:
        with self._lock:
            active = sum(1 for j in self.jobs.values()
                         if j.status in ("queued", "running"))
            return {"active": active, "total": len(self.jobs)}
