"""Start ORKESTRAI on loopback and open it in the browser.

Usage: uv run --locked python -m app.launcher [--host HOST] [--port PORT] [--no-browser]
"""

import argparse
import http.client
import sys
import threading
import time
import webbrowser

import uvicorn
from fastapi import FastAPI

from app import providers, serve

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
# How long to wait for the server before giving up on opening the browser.
READY_TIMEOUT_SECONDS = 30


def port_number(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid port: {value}") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"port must be between 1 and 65535: {value}")
    return port


def parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m app.launcher",
        description="Serve ORKESTRAI on this machine and open it in the browser.",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"loopback address to listen on (default {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=port_number,
        default=DEFAULT_PORT,
        help=f"port to listen on (default {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--no-browser", action="store_true", help="do not open the browser"
    )
    arguments = parser.parse_args(argv)
    # ORKESTRAI has no authentication, so it must never listen on a network.
    if not providers.is_loopback(arguments.host):
        parser.error(
            "--host must be a loopback address, such as 127.0.0.1, "
            f"not {arguments.host}."
        )
    return arguments


def address(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def open_when_ready(url: str, host: str, port: int) -> threading.Thread:
    """Open the browser once the server answers, in a background thread."""

    def wait_and_open() -> None:
        deadline = time.monotonic() + READY_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            connection = http.client.HTTPConnection(host, port, timeout=1)
            try:
                connection.request("GET", serve.API_PREFIX + "/health")
                if connection.getresponse().status == 200:
                    webbrowser.open(url)
                    return
            except OSError:
                pass
            finally:
                connection.close()
            time.sleep(0.2)

    thread = threading.Thread(target=wait_and_open, daemon=True)
    thread.start()
    return thread


def serve_forever(app: FastAPI, host: str, port: int) -> None:
    uvicorn.run(app, host=host, port=port)


def main(argv: list[str] | None = None) -> int:
    arguments = parse_arguments(argv)
    dist = serve.FRONTEND_DIST
    if not (dist / "index.html").is_file():
        print(
            f"The frontend build is missing: {dist / 'index.html'} does not exist.\n"
            "Run scripts/install.sh from the repository root, "
            "or `npm ci && npm run build` in frontend/.",
            file=sys.stderr,
        )
        return 1
    url = f"http://{address(arguments.host, arguments.port)}/"
    print(f"ORKESTRAI is starting at {url} (press Ctrl+C to stop).")
    if not arguments.no_browser:
        open_when_ready(url, arguments.host, arguments.port)
    serve_forever(serve.create_app(dist), arguments.host, arguments.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
