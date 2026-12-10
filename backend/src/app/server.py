"""Entry point for running the FastAPI API server.

Usage:
  python -m app.server
"""

import os

import uvicorn

from .main import app

if __name__ == "__main__":
    # Render injects $PORT; local/Docker default to 8000 when unset.
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
