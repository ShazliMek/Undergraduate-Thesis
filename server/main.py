"""Start from any directory with python server/main.py."""
from pathlib import Path
import sys
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __name__ == "__main__":
    uvicorn.run("server.app.app:app", host="127.0.0.1", port=8000, reload=True,
                reload_dirs=[str(Path(__file__).resolve().parent)])
