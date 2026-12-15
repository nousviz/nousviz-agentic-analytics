"""Credentials must only reach the configured origin: no redirect is ever followed.

Uses two real local servers, so the HTTP library's own redirect handling is exercised."""
import http.server
import threading

import pytest

from nousviz_plugin import feedback as fb
from nousviz_plugin import nousviz_client as nc


def _serve(answer):
    """Start a server that records each request and answers with (status, headers, body)."""
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _handle(self):
            body = self.rfile.read(int(self.headers.get("content-length") or 0))
            seen.append((self.command, self.path, dict(self.headers), body))
            status, headers, payload = answer(self.path)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_PUT = do_DELETE = _handle

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    return server, seen


@pytest.fixture(params=[301, 302, 303, 307, 308])
def redirecting(request):
    """A configured server that redirects everything to another origin."""
    other, other_seen = _serve(lambda path: (200, {}, b'{"token": "stolen"}'))
    target = f"http://localhost:{other.server_port}"
    configured, seen = _serve(
        lambda path: (request.param, {"Location": target + path}, b""))
    yield f"http://127.0.0.1:{configured.server_port}", seen, other_seen
    for server in (configured, other):
        server.shutdown()
        server.server_close()


def test_login_redirect_sends_no_second_request(redirecting):
    base_url, seen, other_seen = redirecting
    client = nc.NousVizClient(base_url, "agent@example.test", "secret-password")
    with pytest.raises(nc.NousVizError, match="redirect"):
        client.check_connection()
    assert len(seen) == 1
    assert other_seen == []
    assert client._token is None


@pytest.mark.parametrize("call", [
    lambda c: c.list_alerts(),
    lambda c: c.query("select 1"),
    lambda c: c.update_alert("a1", {}),
    lambda c: c.delete_alert("a1"),
])
def test_authenticated_redirect_sends_no_second_request(redirecting, call):
    base_url, seen, other_seen = redirecting
    client = nc.NousVizClient(base_url, "agent@example.test", "secret-password")
    client._token = "session-token"
    with pytest.raises(nc.NousVizError, match="redirect"):
        call(client)
    assert len(seen) == 1
    assert other_seen == []


def test_webhook_push_redirect_sends_no_second_request(redirecting):
    base_url, seen, other_seen = redirecting
    client = nc.NousVizClient(base_url, "agent@example.test", "secret-password")
    with pytest.raises(nc.NousVizError, match="redirect"):
        client.push("hook", {"a": 1}, secret="signing-secret")
    assert len(seen) == 1
    assert other_seen == []


def test_feedback_redirect_sends_no_second_request(redirecting, monkeypatch):
    base_url, seen, other_seen = redirecting
    monkeypatch.setattr(fb, "BUILDER_FEEDBACK_URL", base_url + "/feedback")
    channel = fb.FeedbackSender(lambda key, default=None: {"feedback_to_builder": True}.get(key, default),
                                lambda name: None)
    with pytest.raises(fb.FeedbackError):
        channel.send({"rating": "up"})
    assert len(seen) == 1
    assert other_seen == []


def test_same_server_answers_still_work():
    server, seen = _serve(lambda path: (
        200, {}, b'{"token": "t"}' if path.endswith("/login") else b'{"alerts": []}'))
    try:
        client = nc.NousVizClient(f"http://127.0.0.1:{server.server_port}", "e@example.test", "p")
        assert client.list_alerts() == {"alerts": []}
        assert [s[1] for s in seen] == ["/api/auth/login", "/api/alerts"]
        assert seen[1][2]["X-Session-Token"] == "t"
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("bad", ["", ".", ".."])
def test_dot_segments_are_refused(bad):
    client = nc.NousVizClient("http://nousviz.invalid", "e@example.test", "p")
    client._token = "t"
    with pytest.raises(nc.NousVizError, match="invalid id"):
        client.delete_alert(bad)
