# ORKESTRAI contributor instructions

- Use Python 3.12 and uv for the backend. Keep `backend/uv.lock` in sync with `backend/pyproject.toml`.
- Use npm for the frontend. Keep `frontend/package-lock.json` in sync with `frontend/package.json`.
- Open `README.md` for startup and verification commands and `docs/DEVELOPMENT_STATUS.md` for the current scope.
- Keep the default development server on loopback.
- Do not connect a model provider, send project data off-machine, or publish changes without explicit authorization.
- Implement one approved phase at a time. Run the relevant tests before reporting a behavior change.
