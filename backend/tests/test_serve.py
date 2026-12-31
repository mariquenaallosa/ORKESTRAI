import asyncio
from uuid import uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main, serve, storage

INDEX = "<!doctype html><title>ORKESTRAI</title>"
SCRIPT = "console.log('orkestrai')"
IMMUTABLE = "public, max-age=31536000, immutable"


@pytest.fixture
def dist(tmp_path):
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX)
    (folder / "assets" / "index-a1b2c3.js").write_text(SCRIPT)
    (folder / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("not public")
    return folder


def get(app, *paths):
    async def fetch():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return [await client.get(path) for path in paths]

    return asyncio.run(fetch())


def test_the_root_serves_the_frontend(dist):
    [response] = get(serve.create_app(dist), "/")

    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/control", "/calendar", "/workflows/abc/edit"])
def test_client_routes_return_the_frontend_on_reload(dist, path):
    [response] = get(serve.create_app(dist), path)

    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["cache-control"] == "no-cache"


def test_hashed_assets_are_cached_for_a_year(dist):
    [script, icon] = get(
        serve.create_app(dist), "/assets/index-a1b2c3.js", "/favicon.svg"
    )

    assert script.status_code == 200
    assert script.text == SCRIPT
    assert script.headers["cache-control"] == IMMUTABLE
    # Files without a content hash in their name must be revalidated.
    assert icon.status_code == 200
    assert icon.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/assets/missing.js", "/missing.png"])
def test_a_missing_file_is_not_found_instead_of_the_frontend(dist, path):
    [response] = get(serve.create_app(dist), path)

    assert response.status_code == 404
    assert INDEX not in response.text


@pytest.mark.parametrize("path", ["/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt"])
def test_files_outside_the_build_are_never_served(dist, path):
    [response] = get(serve.create_app(dist), path)

    assert response.status_code == 404
    assert "not public" not in response.text


def test_the_api_lives_under_the_api_prefix(dist):
    [health, missing, agents] = get(
        serve.create_app(dist), "/api/health", "/api/does-not-exist", "/api/agents"
    )

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    # An unknown API path is an API 404, never the frontend.
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Not Found"}
    assert agents.status_code == 200
    assert isinstance(agents.json(), list)


def test_without_a_build_only_the_api_is_served(tmp_path):
    app = serve.create_app(tmp_path / "missing")
    [root, health] = get(app, "/", "/api/health")

    assert root.status_code == 404
    assert health.json() == {"status": "ok"}


def test_starting_the_root_app_starts_the_api(dist):
    run_id = uuid4()
    storage.create_run(
        main.database(), run_id=run_id, workflow_id="copy-review", brief="brief"
    )
    app = serve.create_app(dist)

    async def start():
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(start())

    # The API startup marks runs a stopped server left running as interrupted.
    assert storage.get_run(main.database(), run_id).status == "interrupted"
