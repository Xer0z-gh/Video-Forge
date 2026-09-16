"""The HTTP layer itself: per-server service binding and thread safety.

ThreadingHTTPServer dispatches requests concurrently while EditSession is
not thread-safe — the handler must serialize service access. This hammers
a live server with parallel mutations and asserts none are lost."""

import http.client
import json
import threading

from kernel_helpers import base_doc
from videoforge.core import EditSession
from videoforge.shell import KernelService
from videoforge.shell.server import make_server

THREADS = 8
REQUESTS_PER_THREAD = 5


def _post(port: int, path: str, body: dict) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", path, json.dumps(body),
                     {"Content-Type": "application/json"})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read())
    finally:
        conn.close()


def _get(port: int, path: str) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read())
    finally:
        conn.close()


def test_concurrent_mutations_are_serialized_and_none_lost():
    service = KernelService(EditSession(base_doc()))
    server = make_server(service, port=0)  # ephemeral port
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    statuses: list[int] = []
    lock = threading.Lock()

    def worker(tid: int):
        for i in range(REQUESTS_PER_THREAD):
            op = {"kind": "set_clip_property",
                  "payload": {"sequence_id": "seq1", "track_id": "v1",
                              "clip_id": "c1", "name": f"p{tid}_{i}",
                              "prop": {"value": 1.0, "keyframes": []}}}
            status, _ = _post(port, "/api/dispatch", {"op": op})
            with lock:
                statuses.append(status)

    try:
        workers = [threading.Thread(target=worker, args=(t,))
                   for t in range(THREADS)]
        for w in workers:
            w.start()
        for w in workers:
            w.join()

        total = THREADS * REQUESTS_PER_THREAD
        assert statuses == [200] * total
        status, state = _get(port, "/api/state")
        assert status == 200
        assert state["revision"] == total       # no lost updates
        assert state["undo_depth"] == total
        # every distinct property landed on the clip
        assert service.doc.clip("seq1", "v1", "c1").properties.keys() >= {
            f"p{t}_{i}" for t in range(THREADS) for i in range(REQUESTS_PER_THREAD)}
    finally:
        server.shutdown()
        server.server_close()


def test_two_servers_do_not_share_service_state():
    s1 = KernelService(EditSession(base_doc()))
    s2 = KernelService(EditSession(base_doc()))
    srv1 = make_server(s1, port=0)
    srv2 = make_server(s2, port=0)
    try:
        assert srv1.RequestHandlerClass.service is s1
        assert srv2.RequestHandlerClass.service is s2
        assert (srv1.RequestHandlerClass.lock
                is not srv2.RequestHandlerClass.lock)
    finally:
        srv1.server_close()
        srv2.server_close()


def test_service_error_maps_to_http_400():
    service = KernelService(EditSession(base_doc()))
    server = make_server(service, port=0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, body = _post(port, "/api/changeset/apply", {"id": "ghost"})
        assert status == 400
        assert "not found" in body["error"]
        # a bad request must not have mutated anything
        assert service.doc.revision == 0
    finally:
        server.shutdown()
        server.server_close()
