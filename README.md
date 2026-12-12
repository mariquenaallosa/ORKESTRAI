# ORKESTRAI

A local-first platform for building and supervising AI agent workflows.

**Developed by Mariquena Allosa**

## Run the backend

Requires Python 3.12 and uv. From the repository root:

```sh
cd backend
uv sync --locked
uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- [Health endpoint](http://127.0.0.1:8000/health): returns `{"status":"ok"}` when the API is running. It does not check a database or model provider.
- [Swagger UI](http://127.0.0.1:8000/docs): open `GET /health`, then select **Try it out** and **Execute**. Swagger UI uses CDN assets by default.
- [OpenAPI schema](http://127.0.0.1:8000/openapi.json): the machine-readable API contract Swagger UI displays.

The first dependency sync can require network access. The health endpoint itself does not need an internet connection.

## Run the checks

From `backend/`:

```sh
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
```

See [development status](docs/DEVELOPMENT_STATUS.md) for the current scope.
