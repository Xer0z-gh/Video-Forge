"""Exercise the local editor's trust boundary with real HTTP requests."""
import http.client
import threading

import pytest

from videoforge.shell import server as shell


class Service:
    mutations = 0

    def undo(self):
        self.mutations += 1
        return {"ok": True}

    def state(self):
        return {"ok": True}


@pytest.fixture
def editor():
    service = Service()
    server = shell.make_server(service, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server, service
    server.shutdown()
    server.server_close()


def request(editor, method, path, headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", editor[0].server_port, timeout=3)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


@pytest.mark.parametrize("origin", ["https://attacker.invalid", "null", "http://localhost.attacker.invalid", "http://127.0.0.1:1"])
def test_cross_origin_edit_is_rejected(editor, origin):
    status, _ = request(editor, "POST", "/api/undo", {"Origin": origin, "Content-Type": "text/plain"}, "{}")
    assert status == 403
    assert editor[1].mutations == 0


@pytest.mark.parametrize("host", ["attacker.invalid", "localhost.attacker.invalid", "127.0.0.1:1"])
def test_rebound_host_cannot_read_state(editor, host):
    assert request(editor, "GET", "/api/state", {"Host": host})[0] == 403


def test_same_origin_and_local_api_edits_still_work(editor):
    origin = f"http://127.0.0.1:{editor[0].server_port}"
    assert request(editor, "POST", "/api/undo", {"Origin": origin, "Content-Type": "application/json"}, "{}")[0] == 200
    assert request(editor, "POST", "/api/undo", {"Content-Type": "application/json"}, "{}")[0] == 200
    assert editor[1].mutations == 2


def test_cross_site_request_without_origin_is_rejected(editor):
    assert request(editor, "GET", "/api/state", {"Sec-Fetch-Site": "cross-site"})[0] == 403


def test_static_sibling_cannot_escape_root(editor, tmp_path, monkeypatch):
    static = tmp_path / "static"
    static.mkdir()
    sibling = tmp_path / "static-private"
    sibling.mkdir()
    (sibling / "private.txt").write_text("synthetic private data")
    monkeypatch.setattr(shell, "STATIC", static)
    assert request(editor, "GET", "/../static-private/private.txt")[0] == 404


def test_public_bind_is_rejected():
    with pytest.raises(ValueError, match="loopback"):
        shell.make_server(Service(), host="0.0.0.0", port=0)
