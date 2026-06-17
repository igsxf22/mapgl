# backend/main.py
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, Dict, Any
from pathlib import Path
import os
import uuid
from dotenv import load_dotenv

from stream_models import BrowserPublishAnswer, BrowserPublishOffer
from streaming import BrowserStreamService

load_dotenv(Path(__file__).parent.parent / ".env")

print(f"[backend] Loaded TELEMETRY_HZ={os.getenv('TELEMETRY_HZ', '20')}")


# ============================================
# WebRTC Telemetry Models
# ============================================

class PlatformTelemetry(BaseModel):
    lat: float
    lon: float
    alt: float
    roll: float
    pitch: float
    yaw: float


class MountTelemetry(BaseModel):
    roll: float
    pitch: float
    yaw: float


class CameraTelemetry(BaseModel):
    fov: float
    mode: float = 0.0


class TelemetryMessage(BaseModel):
    platform: PlatformTelemetry
    mount1: MountTelemetry
    mount2: MountTelemetry
    camera: CameraTelemetry
    aux: Optional[Dict[str, float]] = None


_last_webrtc_telemetry: Optional[TelemetryMessage] = None
webrtc_sessions: Dict[str, Dict[str, Any]] = {}
browser_streams = BrowserStreamService()


def generate_session_id() -> str:
    return uuid.uuid4().hex[:12]


# ============================================
# MJPEG Video Stream Variables
# ============================================

app = FastAPI(title="Free OSM 3D Terrain Viewer")


@app.get("/api/config")
def get_config():
    return {
        "cesiumIonToken": os.getenv("CESIUM_ION_TOKEN", ""),
        "telemetryHz": float(os.getenv("TELEMETRY_HZ", 20)),
        "buildingSSE": float(os.getenv("BUILDING_MAX_SCREEN_SPACE_ERROR", 24)),
        "buildingDynamicError": os.getenv("BUILDING_DYNAMIC_SCREEN_SPACE_ERROR", "true").lower() == "true",
        "basemap": os.getenv("BASEMAP", "street").lower(),
                "canvasWidth": int(os.getenv("CANVAS_WIDTH", 0)) or None,
                "canvasHeight": int(os.getenv("CANVAS_HEIGHT", 0)) or None,
    }


# WebRTC endpoints
@app.post("/webrtc/offer")
async def post_webrtc_offer(payload: Dict[str, Any]):
    session_id = generate_session_id()
    webrtc_sessions[session_id] = {
        "offer": payload.get("sdp"),
        "answer": None,
        "ice_candidates": [],
    }
    return {"session_id": session_id}


@app.post("/webrtc/answer/{session_id}")
async def post_webrtc_answer(session_id: str, payload: Dict[str, Any]):
    sess = webrtc_sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    sess["answer"] = payload.get("sdp")
    return {"status": "ok"}


@app.post("/webrtc/ice/{session_id}")
async def post_webrtc_ice(session_id: str, payload: Dict[str, Any]):
    sess = webrtc_sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    candidates = payload.get("candidates") or [payload]
    sess.setdefault("ice_candidates", []).extend(candidates)
    return {"status": "ok"}


@app.get("/webrtc/session/{session_id}")
async def get_webrtc_session(session_id: str):
    sess = webrtc_sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    return sess


@app.post("/stream/browser/offer", response_model=BrowserPublishAnswer)
async def post_browser_stream_offer(payload: BrowserPublishOffer):
    return await browser_streams.accept_browser_offer(payload.sdp)


@app.get("/stream/browser/{session_id}")
async def get_browser_stream_session(session_id: str):
    snapshot = browser_streams.get_session_snapshot(session_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="session not found")
    return snapshot


@app.get("/webrtc/last-telemetry")
async def get_last_webrtc_telemetry():
    if _last_webrtc_telemetry is None:
        return {"message": "no telemetry received yet"}
    return _last_webrtc_telemetry.model_dump()


@app.post("/webrtc/telemetry")
async def post_telemetry(msg: TelemetryMessage):
    global _last_webrtc_telemetry
    _last_webrtc_telemetry = msg
    return {"status": "stored"}


# Static frontend
frontend_dir = Path(__file__).parent.parent / "frontend"
app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=9001, reload=True)