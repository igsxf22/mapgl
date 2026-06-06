from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pathlib import Path
import os
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

app = FastAPI(title="Free OSM 3D Terrain Viewer")

@app.get("/api/config")
def get_config():
    """Only return what's needed for free OSM + optional free Ion terrain."""
    return {
        "cesiumIonToken": os.getenv("CESIUM_ION_TOKEN", ""),
        "defaultView": {
            "longitude": -74.0060,
            "latitude": 40.7128,
            "height": 2000
        }
    }

frontend_dir = Path(__file__).parent.parent / "frontend"
app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=9001, reload=True)

