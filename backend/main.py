






from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, Dict, Any
from pathlib import Path
import os
import uuid
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

print(f"[backend] Loaded TELEMETRY_HZ={os.getenv('TELEMETRY_HZ', '20')} (from .env or default). This controls the value in /api/config and the REST fallback poll rate.")


# ============================================
# PHASE 1: WebRTC Telemetry Models + Signaling
# ============================================

class PlatformTelemetry(BaseModel):
    """Absolute platform pose (from external producer / vendor SDK)."""
    lat: float
    lon: float
    alt: float
    roll: float
    pitch: float
    yaw: float


class MountTelemetry(BaseModel):
    """Relative mount / gimbal attitude (additive to platform)."""
    roll: float
    pitch: float
    yaw: float


class CameraTelemetry(BaseModel):
    """Camera parameters and mode."""
    fov: float
    mode: int = 0


class TelemetryMessage(BaseModel):
    """
    Canonical telemetry packet transmitted over WebRTC DataChannel.

    Full-state per tick (small JSON object). Matches the exact structure the
    user defined for external Python producers.
    """
    platform: PlatformTelemetry
    mount1: Optional[MountTelemetry] = None
    mount2: Optional[MountTelemetry] = None
    camera: CameraTelemetry
    aux: Optional[Dict[str, Any]] = None


# Simple in-memory last-known telemetry (for debugging / fallback GETs)
_last_webrtc_telemetry: Optional[TelemetryMessage] = None


# --------------------------------------------
# Minimal WebRTC Signaling State (REST only for Phase 1)
# --------------------------------------------
webrtc_sessions: Dict[str, Dict[str, Any]] = {}


def generate_session_id() -> str:
    return uuid.uuid4().hex[:12]


# ============================================
# Legacy models (still present for Cesium /api/config bootstrap + transition)
# ============================================

class Platform(BaseModel):
    """A moving platform (drone, aircraft, vehicle, etc).

    This is the source of truth for absolute geographic position and body attitude.
    All attached cameras / sensors derive their position from the platform
    and their rotations relative to the platform's current orientation.
    """
    latitude: float = 40.7128
    longitude: float = -74.0060
    height: float = 120.0             # meters above WGS84 ellipsoid

    # Platform body orientation / attitude
    heading: float = 0.0              # yaw / track (degrees, clockwise from North)
    pitch: float = 0.0                # nose up positive
    roll: float = 0.0



class Camera(BaseModel):
    """A camera (or sensor/gimbal) mounted on a Platform.

    - Position (latitude/longitude/height) is **always inherited** from the parent Platform.
    - Rotation values here are **relative** to the platform's body attitude.
    - Small body-frame mounting offsets are supported (default = 30 cm down).
    - The caller (external system, script, frontend bridge) is responsible
      for supplying correct relative pitch/heading/roll and offsets after any
      necessary client-side calculations. The backend does not perform
      world-space transforms.
    """
    platform_id: str = "default"

    # Body-frame mounting offsets (meters).
    # Recommended convention: +forward, +right, +down.
    offset_forward: float = 0.0
    offset_right: float = 0.0
    offset_down: float = 0.3          # 30 cm default below platform reference

    # Relative gimbal angles (added to the platform's heading/pitch/roll)
    pitch: float = -30.0
    heading: float = 0.0
    roll: float = 0.0

    zoom: Optional[float] = None      # optional convenience field for frontend use


# In-memory current state (dynamically updatable)
_current_platform: Platform = Platform()
_current_camera: Camera = Camera()


# --- Composition helpers (for convenience endpoints only) ---
# These use a deliberately simplified offset transform.
# See "Camera Offset Orientation Math" section in README for the proper treatment.

def compose_effective_view(platform: Platform, camera: Camera) -> dict:
    """Return a flat 'absolute' view by adding camera relatives to platform.

    WARNING: The small body-frame offsets use only a trivial height adjustment.
    For accurate results when offset_forward/right/down + platform attitude matter,
    the caller should perform a proper body→NED rotation (see math explanation).
    """
    p = platform
    c = camera

    # Simple attitude composition (always correct)
    abs_heading = (p.heading or 0) + (c.heading or 0)
    abs_pitch = (p.pitch or 0) + (c.pitch or 0)
    abs_roll = (p.roll or 0) + (c.roll or 0)

    # Very crude position offset (only good when platform is nearly level
    # and camera is looking mostly downward). Real math needs rotation matrix.
    down_offset = (c.offset_down or 0.0)
    abs_height = (p.height or 0.0) - down_offset

    return {
        "latitude": p.latitude,
        "longitude": p.longitude,
        "height": abs_height,
        "heading": abs_heading,
        "pitch": abs_pitch,
        "roll": abs_roll,
        "platform_id": c.platform_id,
    }


app = FastAPI(title="Free OSM 3D Terrain Viewer")


@app.get("/api/config")
def get_config():
    """Initial bootstrap for frontend. Returns both the current platform
    (absolute position + attitude) and the camera (relative to the platform).
    """
    return {
        "cesiumIonToken": os.getenv("CESIUM_ION_TOKEN", ""),
        "telemetryHz": float(os.getenv("TELEMETRY_HZ", 20)),
        "platform": _current_platform.model_dump(),
        "camera": _current_camera.model_dump(),
        # Convenience for older/unaware clients (derived from platform)
        "defaultView": {
            "longitude": _current_platform.longitude,
            "latitude": _current_platform.latitude,
            "height": _current_platform.height,
        }
    }


@app.get("/api/camera", response_model=Camera)
def get_camera() -> Camera:
    """Return the current camera state (rotations and offsets are relative to platform)."""
    return _current_camera


@app.post("/api/camera", response_model=Camera)
def set_camera(camera: Camera) -> Camera:
    """Replace the entire camera state (use relative pitch/heading/roll + offsets)."""
    global _current_camera
    _current_camera = camera
    return _current_camera


@app.patch("/api/camera", response_model=Camera)
def update_camera(patch: dict) -> Camera:
    """
    Partially update the camera.
    Only relative fields and platform mounting offsets are valid.
    Positional fields (lat/lon/height) are ignored / no longer present on Camera.
    Example:
        { "pitch": -65, "heading": 15, "offset_down": 0.4 }
    """
    global _current_camera
    # We intentionally do not support lat/lon/height on camera anymore.
    # Strip them out if a legacy caller accidentally sends them.
    for bad in ("latitude", "longitude", "height"):
        patch.pop(bad, None)
    updated = _current_camera.model_copy(update=patch)
    _current_camera = updated
    return _current_camera


# === Platform endpoints (absolute position + attitude) ===

@app.get("/api/platform", response_model=Platform)
def get_platform() -> Platform:
    """Return the current platform state (absolute world position + attitude)."""
    return _current_platform


@app.post("/api/platform", response_model=Platform)
def set_platform(platform: Platform) -> Platform:
    """Replace the entire platform state."""
    global _current_platform
    _current_platform = platform
    return _current_platform


@app.patch("/api/platform", response_model=Platform)
def update_platform(patch: dict) -> Platform:
    """
    Partially update platform position/attitude.
    Example:
        { "latitude": 48.8566, "longitude": 2.3522, "height": 450, "heading": 215 }
    """
    global _current_platform
    updated = _current_platform.model_copy(update=patch)
    _current_platform = updated
    return _current_platform


# === Combined state endpoint (convenience) ===

@app.get("/api/state")
def get_state():
    """Returns the full current state: platform + relative camera + a pre-composed
    'effective' view (using the simplified offset math).

    Useful for:
    - Initial loads
    - External systems that want one call
    - Debugging

    Live high-frequency control should still prefer the separate PATCH endpoints.
    """
    effective = compose_effective_view(_current_platform, _current_camera)
    return {
        "platform": _current_platform.model_dump(),
        "camera": _current_camera.model_dump(),
        "effective": effective,
        # Keep the old top-level keys for minimal disruption to very old clients
        "camera_legacy": _current_camera.model_dump(),  # renamed to avoid confusion
    }


# ============================================
# WebRTC Signaling + Telemetry Ingestion Endpoints (Phase 1)
# ============================================

@app.post("/webrtc/offer")
async def post_webrtc_offer(payload: Dict[str, Any]):
    """
    Phase 1 minimal signaling.
    External Python sender (aiortc) or the browser can post an SDP offer.
    Returns a short session_id the other peer can use.
    """
    session_id = generate_session_id()
    webrtc_sessions[session_id] = {
        "offer": payload.get("sdp"),
        "answer": None,
        "ice_candidates": [],
    }
    return {"session_id": session_id}


@app.post("/webrtc/answer/{session_id}")
async def post_webrtc_answer(session_id: str, payload: Dict[str, Any]):
    """The answering peer posts its SDP answer."""
    sess = webrtc_sessions.get(session_id)
    if not sess:
        return {"error": "session not found"}, 404
    sess["answer"] = payload.get("sdp")
    return {"status": "ok"}


@app.post("/webrtc/ice/{session_id}")
async def post_webrtc_ice(session_id: str, payload: Dict[str, Any]):
    """Both peers post ICE candidates here."""
    sess = webrtc_sessions.get(session_id)
    if not sess:
        return {"error": "session not found"}, 404
    candidates = payload.get("candidates") or [payload]
    sess.setdefault("ice_candidates", []).extend(candidates)
    return {"status": "ok"}


@app.get("/webrtc/session/{session_id}")
async def get_webrtc_session(session_id: str):
    """Lightweight polling endpoint so both peers can discover offer/answer/ICE."""
    sess = webrtc_sessions.get(session_id)
    if not sess:
        return {"error": "session not found"}, 404
    return sess


@app.get("/webrtc/last-telemetry")
async def get_last_webrtc_telemetry():
    """Debug helper: return the most recent telemetry message received."""
    if _last_webrtc_telemetry is None:
        return {"message": "no telemetry received yet"}
    return _last_webrtc_telemetry.model_dump()


# Temporary ingestion endpoint (for early testing).
# In the real Phase 1 flow this will be replaced by the DataChannel receiver.
@app.post("/webrtc/telemetry")
async def post_telemetry(msg: TelemetryMessage):
    """Accept a full TelemetryMessage (used by sender until DataChannel is wired)."""
    global _last_webrtc_telemetry
    _last_webrtc_telemetry = msg
    # For now just store it; later we will also push this to the browser over the DataChannel.
    return {"status": "stored", "session_telemetry": True}


frontend_dir = Path(__file__).parent.parent / "frontend"
app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="static")



if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=9001, reload=True)
