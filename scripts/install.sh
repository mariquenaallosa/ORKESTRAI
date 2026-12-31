#!/usr/bin/env bash
# Install ORKESTRAI's dependencies and build the frontend, inside this checkout.
#
# Usage, from anywhere: bash scripts/install.sh
#
# Nothing is installed globally: Python packages go to backend/.venv and npm
# packages to each project's node_modules/. The script stops with a message
# when a required tool is missing or too old.
set -euo pipefail

SCRIPT_DIR="${BASH_SOURCE[0]%/*}"
[[ "$SCRIPT_DIR" == "${BASH_SOURCE[0]}" ]] && SCRIPT_DIR=.
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

fail() {
  printf 'install.sh: %s\n' "$1" >&2
  exit 1
}

step() {
  printf '\n==> %s\n' "$1"
}

# Node.js versions frontend/package.json and remotion-studio/package.json accept.
node_supported() {
  local version="$1" major minor
  [[ "$version" =~ ^v([0-9]+)\.([0-9]+)\.[0-9]+ ]] || return 1
  major="${BASH_REMATCH[1]}"
  minor="${BASH_REMATCH[2]}"
  ((major == 22 && minor >= 22)) || ((major == 24 && minor >= 15)) || ((major >= 26))
}

step "Checking requirements"
command -v uv >/dev/null 2>&1 ||
  fail "uv is required and was not found. See https://docs.astral.sh/uv/getting-started/installation/"
uv python find ">=3.12,<3.13" >/dev/null 2>&1 ||
  fail "Python 3.12 is required and was not found. Install it, or run: uv python install 3.12"
command -v node >/dev/null 2>&1 ||
  fail "Node.js 22.22, 24.15, or 26 and newer is required and was not found. See https://nodejs.org/en/download"
NODE_VERSION="$(node --version)"
node_supported "$NODE_VERSION" ||
  fail "Node.js $NODE_VERSION is not supported. Use 22.22, 24.15, or 26 and newer."
command -v npm >/dev/null 2>&1 || fail "npm is required and was not found. It ships with Node.js."
printf 'uv, Python 3.12, Node.js %s and npm found.\n' "$NODE_VERSION"
if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  printf 'Note: FFmpeg and FFprobe were not found. Everything except video rendering works without them.\n'
fi

step "Backend: uv sync --locked"
(cd "$ROOT/backend" && uv sync --locked)

step "Frontend: npm ci && npm run build"
(cd "$ROOT/frontend" && npm ci && npm run build)

step "Video studio: npm ci"
(cd "$ROOT/remotion-studio" && npm ci)

step "Done"
printf 'Start ORKESTRAI with:\n  cd backend && uv run --locked python -m app.launcher\n'
