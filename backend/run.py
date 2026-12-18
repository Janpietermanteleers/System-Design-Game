"""Start the dev server: uv run run.py"""

import os

import uvicorn

if __name__ == "__main__":
    # Keep designs across restarts while developing. Remove this line to use memory only.
    os.environ.setdefault("DESIGNS_DIR", "data")

    uvicorn.run(
        "src.api:create_app",
        factory=True,
        host="127.0.0.1",
        port=8000,
        reload=True,  # restart when you change code
        reload_dirs=["src"],  # only watch your code, not the saved designs
    )
