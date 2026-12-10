"""Entry point for running the FastAPI API server.

Usage:
  python -m app.server
"""

import uvicorn

from .main import app

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
