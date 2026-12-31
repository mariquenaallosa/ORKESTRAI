import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import launcher, serve


@pytest.fixture
def started(monkeypatch):
    """Record the server and browser the launcher would start."""
    calls = {"servers": [], "browsers": []}

    def serve_forever(app, host, port):
        calls["servers"].append((app, host, port))

    def open_when_ready(url, _host, _port):
        calls["browsers"].append(url)

    monkeypatch.setattr(launcher, "serve_forever", serve_forever)
    monkeypatch.setattr(launcher, "open_when_ready", open_when_ready)
    return calls


@pytest.fixture
def dist(tmp_path, monkeypatch):
    folder = tmp_path / "dist"
    folder.mkdir()
    (folder / "index.html").write_text("<!doctype html>")
    monkeypatch.setattr(serve, "FRONTEND_DIST", folder)
    return folder


def test_the_launcher_serves_on_loopback_and_opens_the_browser(started, dist, capsys):
    assert launcher.main([]) == 0

    [(app, host, port)] = started["servers"]
    assert (host, port) == ("127.0.0.1", 8000)
    assert [route.path for route in app.routes][-2:] == ["/api", ""]
    assert started["browsers"] == ["http://127.0.0.1:8000/"]
    assert "http://127.0.0.1:8000/" in capsys.readouterr().out


def test_no_browser_only_starts_the_server(started, dist):
    assert launcher.main(["--no-browser", "--port", "8123", "--host", "localhost"]) == 0

    [(_app, host, port)] = started["servers"]
    assert (host, port) == ("localhost", 8123)
    assert started["browsers"] == []


def test_an_ipv6_loopback_url_is_bracketed(started, dist):
    assert launcher.main(["--host", "::1"]) == 0

    assert started["browsers"] == ["http://[::1]:8000/"]


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::", "example.com"])
def test_a_host_off_loopback_is_rejected(started, dist, host, capsys):
    with pytest.raises(SystemExit) as error:
        launcher.main(["--host", host])

    assert error.value.code == 2
    assert f"--host must be a loopback address, such as 127.0.0.1, not {host}." in (
        capsys.readouterr().err
    )
    assert started["servers"] == []


@pytest.mark.parametrize("port", ["0", "70000", "http"])
def test_an_invalid_port_is_rejected(started, dist, port):
    with pytest.raises(SystemExit) as error:
        launcher.main(["--port", port])

    assert error.value.code == 2
    assert started["servers"] == []


def test_a_missing_frontend_build_stops_with_a_clear_message(
    started, tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(serve, "FRONTEND_DIST", tmp_path / "dist")

    assert launcher.main([]) == 1

    err = capsys.readouterr().err
    assert "The frontend build is missing" in err
    assert "scripts/install.sh" in err
    assert started["servers"] == []
    assert started["browsers"] == []


def test_the_browser_opens_once_the_api_answers(monkeypatch):
    opened = []
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)

    class Health(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/api/health" else 404)
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Health)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{port}/"
        launcher.open_when_ready(url, "127.0.0.1", port).join(timeout=5)
    finally:
        server.shutdown()
        server.server_close()

    assert opened == [url]
