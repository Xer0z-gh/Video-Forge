"""S4 polish internals: peak-envelope math, the background render queue
(snapshot isolation, failure containment), and the service render API."""

import time
from array import array

import pytest

from kernel_helpers import base_doc
from videoforge.core import EditSession
from videoforge.previews import peaks_from_pcm
from videoforge.shell import KernelService, ServiceError
from videoforge.shell.jobs import RenderQueue


def _wait(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


# ------------------------------------------------------------ peak math

def test_peaks_from_pcm_buckets_and_normalization():
    # rate 8000, 25/s -> 320 samples per bucket
    pcm = array("h", [16384] * 320 + [32767] * 320).tobytes()
    assert peaks_from_pcm(pcm, rate=8000, per_second=25) == [50, 100]


def test_peaks_from_pcm_silence_and_empty():
    assert peaks_from_pcm(b"") == []
    silent = array("h", [0] * 640).tobytes()
    assert peaks_from_pcm(silent, rate=8000, per_second=25) == [0, 0]


def test_peaks_from_pcm_tolerates_odd_byte_tail():
    pcm = array("h", [1000] * 320).tobytes() + b"\x01"  # torn final sample
    assert len(peaks_from_pcm(pcm, rate=8000, per_second=25)) == 1


# --------------------------------------------------------- render queue

def test_queue_runs_job_from_snapshot_and_reports(tmp_path):
    seen = {}

    def runner(job, doc, project_dir):
        seen["doc"] = doc
        job.log.append("rendering...")
        return {"duration_s": 1.5, "segments": 2}

    queue = RenderQueue(runner=runner)
    doc = base_doc()
    snapshot = doc.copy()
    job = queue.submit(snapshot, tmp_path / "out.mp4", {"preset": None}, tmp_path)
    assert _wait(lambda: job.status == "done")
    assert job.result == {"duration_s": 1.5, "segments": 2}
    assert "rendering..." in job.log
    assert seen["doc"] is snapshot          # renders the snapshot it was given
    assert queue.counts() == {"active": 0, "total": 1}
    assert queue.snapshot()[0]["status"] == "done"


def test_queue_contains_failures():
    def runner(job, doc, project_dir):
        raise RuntimeError("ffmpeg exploded")

    queue = RenderQueue(runner=runner)
    job = queue.submit(base_doc(), "x.mp4", {}, ".")
    assert _wait(lambda: job.status == "failed")
    assert "ffmpeg exploded" in job.error
    # the queue survives and accepts more work
    ok = queue.submit(base_doc(), "y.mp4", {}, ".")
    assert _wait(lambda: ok.status == "failed")  # same runner, but no crash
    assert queue.counts()["total"] == 2


# ---------------------------------------------------------- service API

def test_start_render_snapshots_under_lock(tmp_path):
    captured = {}

    def runner(job, doc, project_dir):
        captured["doc"] = doc
        return {"duration_s": 1.0, "segments": 1}

    service = KernelService(EditSession(base_doc()), project_dir=tmp_path,
                            render_queue=RenderQueue(runner=runner))
    out = service.start_render({"preset": None, "captions": "none"})
    assert out["job"]["status"] in ("queued", "running", "done")
    assert out["renders"]["total"] == 1
    assert _wait(lambda: captured.get("doc") is not None)
    assert captured["doc"] is not service.doc          # true snapshot
    assert captured["doc"].to_dict() == service.doc.to_dict()
    assert _wait(lambda: service.jobs()["renders"]["active"] == 0)
    assert service.jobs()["jobs"][0]["status"] == "done"


def test_start_render_validates_inputs(tmp_path):
    service = KernelService(EditSession(base_doc()), project_dir=tmp_path,
                            render_queue=RenderQueue(runner=lambda *a: {}))
    with pytest.raises(ServiceError, match="preset"):
        service.start_render({"preset": "betamax"})
    with pytest.raises(ServiceError, match="caption"):
        service.start_render({"captions": "comic-sans"})


def test_start_render_requires_project_context():
    service = KernelService(EditSession(base_doc()))  # embedded: no dir/queue
    with pytest.raises(ServiceError, match="embedded"):
        service.start_render({})


def test_state_carries_asset_manifest_and_render_counts():
    service = KernelService(EditSession(base_doc()),
                            previews={"asset1": {"peaks_per_second": 25,
                                                 "peaks_count": 500,
                                                 "thumbs": 10,
                                                 "interval_s": 2.0}})
    s = service.state()
    assert s["assets"]["asset1"]["peaks_count"] == 500
    assert s["assets"]["asset1"]["thumb_interval_s"] == 2.0
    assert s["renders"] == {"active": 0, "total": 0}
