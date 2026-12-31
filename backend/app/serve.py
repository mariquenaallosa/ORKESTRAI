"""The app the launcher serves: the API under /api and the built frontend at /.

The development setup still runs `app.main:app` behind the Vite proxy.
"""

from pathlib import Path, PurePosixPath

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from app import main

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
API_PREFIX = "/api"
# Vite puts a content hash in every file name under assets/, so a changed file
# always gets a new URL.
HASHED_ASSETS = "assets/"
IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"


class SinglePageApp(StaticFiles):
    """Serve the build, and index.html for client routes such as /control."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            # A path with a file extension is a missing file, not a route.
            if error.status_code != 404 or "." in PurePosixPath(path).name:
                raise
            response = await super().get_response("index.html", scope)
        hashed = path.startswith(HASHED_ASSETS) and response.status_code < 400
        response.headers["Cache-Control"] = IMMUTABLE if hashed else REVALIDATE
        return response


def create_app(dist: Path = FRONTEND_DIST) -> FastAPI:
    """Mount the API at /api and, when it was built, the frontend at /."""
    root = FastAPI(
        title="ORKESTRAI",
        version=main.app.version,
        # Mounted apps do not run their own startup, so run the API's here.
        lifespan=lambda _root: main.app.router.lifespan_context(main.app),
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    root.mount(API_PREFIX, main.app)
    if (dist / "index.html").is_file():
        root.mount("/", SinglePageApp(directory=dist, html=True))
    return root


app = create_app()
