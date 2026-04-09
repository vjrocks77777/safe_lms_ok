#!/usr/bin/env bash
set -e

# Start the FastAPI app with Uvicorn.
# Use PORT from the environment, otherwise default to 8000.
PORT="${PORT:-8000}"

if [[ ! -x ".venv/bin/python" ]]; then
  echo "Error: virtual environment not found or Python is not executable at .venv/bin/python"
  echo "Create it with: python3 -m venv .venv && ./.venv/bin/python -m pip install --upgrade pip"
  exit 1
fi

./.venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port "$PORT"
