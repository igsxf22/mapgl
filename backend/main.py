# backend/main.py
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, Dict, Any
from pathlib import Path
import os
import uuid
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

print(f"[backend] Loaded TELEMETRY_HZ={os.getenv('TELEMETRY_HZ', '20')} (from .env or default). This controls the REST fallback poll rate.")


# ============================================
# WebRTC Telemetry Models + Signaling
# ============================================

class PlatformTelemetry(BaseModel):
    """Absolute platform pose (from external producer)."""
    lat: float
    lon: float
    alt: float
    roll: float
    pitch: float
    yaw: float


class MountTelemetry(BaseModel):
    """Relative mount / gimbal attitude."""
    roll: float
    pitch: float
    yaw: float


class CameraTelemetry(BaseModel):
    """Camera parameters."""
    fov: float
    mode: float = 0.0


class TelemetryMessage(BaseModel):
    """
    Canonical telemetry packet. Must contain exactly 24 float values total:
    platform(6) + mount1(3) + mount2(3) + camera(2) + aux(10)
    """
    platform: PlatformTelemetry
    mount1: MountTelemetry
    mount2: MountTelemetry
    camera: CameraTelemetry
    aux: Optional[Dict[str, float]] = None


# In-memory last-known telemetry (for REST fallback)
_last_webrtc_telemetry: Optional[TelemetryMessage] = None


# WebRTC signaling state
webrtc_sessions: Dict[str, Dict[str, Any]] = {}


def generate_session_id() -> str:
    return uuid.uuid4().hex[:12]


app = FastAPI(title="Free OSM 3D Terrain Viewer")


@app.get("/api/config")
def get_config():
    return {
        "cesiumIonToken": os.getenv("CESIUM_ION_TOKEN", ""),
        "telemetryHz": float(os.getenv("TELEMETRY_HZ", 20)),
    }


# ============================================
# WebRTC Signaling + Telemetry Endpoints
# ============================================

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
        return {"error": "session not found"}, 404
    sess["answer"] = payload.get("sdp")
    return {"status": "ok"}


@app.post("/webrtc/ice/{session_id}")
async def post_webrtc_ice(session_id: str, payload: Dict[str, Any]):
    sess = webrtc_sessions.get(session_id)
    if not sess:
        return {"error": "session not found"}, 404
    candidates = payload.get("candidates") or [payload]
    sess.setdefault("ice_candidates", []).extend(candidates)
    return {"status": "ok"}


@app.get("/webrtc/session/{session_id}")
async def get_webrtc_session(session_id: str):
    sess = webrtc_sessions.get(session_id)
    if not sess:
        return {"error": "session not found"}, 404
    return sess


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