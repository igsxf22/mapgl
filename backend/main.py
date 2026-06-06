from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pathlib import Path
import os
from dotenv import load_dotenv

# Load environment variables from .env in webgl root
load_dotenv(Path(__file__).parent.parent / ".env")

app = FastAPI()


@app.get("/api/config")
def get_config():
    return {
        "cesiumIonToken": os.getenv("CESIUM_ION_TOKEN", ""),
        "defaultView": {
            "longitude": -74.0060,
            "latitude": 40.7128,
            "height": 2000
        }
    }


# IMPORTANT: mount static files LAST so the "/" catch-all does not shadow API routes
frontend_dir = Path(__file__).parent.parent / "frontend"
app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="static")


# Allow simple dev run:   cd webgl/backend && uv run main.py
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=9001, reload=True)