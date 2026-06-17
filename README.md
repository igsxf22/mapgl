# Free OSM 3D Terrain + OpenStreetMap Layers

Minimal FastAPI + CesiumJS viewer using only free public data.

- Free OpenStreetMap raster tiles
- Optional free Cesium World Terrain (via Ion free token)

## Quick Start

```bash
cp .env.example .env
cd backend
uv run main.py
```

Open http://localhost:9001

## Telemetry (Live Updates)

The system uses **WebRTC DataChannel** (preferred) or REST fallback.

See [RELAY_README.md](RELAY_README.md) for the full protocol, the exact 24-float packet format, signaling flow, and integration examples.

Recommended sender: `backend/scripts/rest_sender.py`

In the browser console after starting the sender:
```js
window.connectTelemetry("your-session-id-here")
```

Telemetry dev scripts:
- `backend/scripts/rest_sender.py` (REST fallback)
- `backend/scripts/webrtc_sender.py` (WebRTC DataChannel telemetry)

## Video Streaming Out

The frontend publishes its rendered Cesium canvas to the backend via WebRTC.
The backend converts incoming frames to MJPEG.

- Ingest offer endpoint: `POST /stream/browser/offer`
- Ingest ICE endpoint: `POST /stream/browser/ice/{session_id}`
- Session stats: `GET /stream/browser/{session_id}`
- MJPEG stream: `GET /stream/video.mjpeg`
- MJPEG status: `GET /stream/browser/mjpeg`

## Gotchas

### 1) `GET /stream/browser/mjpeg` returns 404 even though stream routes exist

Cause:
- Route order matters in FastAPI. If `GET /stream/browser/{session_id}` is declared before `GET /stream/browser/mjpeg`, the literal `mjpeg` path is interpreted as a session ID and returns `session not found`.

Fix:
- Declare `GET /stream/browser/mjpeg` before `GET /stream/browser/{session_id}`.

### 2) Stream UI says `active` but MJPEG status shows no frames

Cause:
- Frontend can keep stale session UI state after a backend restart or dropped peer connection.

What to check:
- `GET /stream/browser/mjpeg` should show `has_frame: true` and increasing `frame_id`.
- `GET /stream/browser/{session_id}` should return `connection_state: connected` and increasing `frame_count`.

Recovery:
- Click `Stop Stream`, then `Start Stream` to create a fresh publish session.

### 3) Offer/answer succeeds but video still does not connect

Cause:
- Missing trickle ICE exchange for browser outbound stream.

Fix:
- Post browser ICE candidates to `POST /stream/browser/ice/{session_id}`.
- Backend should parse and apply candidates to the active `RTCPeerConnection`.

### 4) Occasional 500 errors during ICE candidate handling

Cause:
- Some candidates may be malformed or incomplete depending on browser/network timing.

Fix:
- Backend should ignore invalid candidates with a warning instead of failing the whole request.

## Configuration

- `CESIUM_ION_TOKEN` — optional (for real 3D terrain)
- `TELEMETRY_HZ` — controls update rate for both DataChannel and REST fallback

## Dependency Management

This project is uv-native. Use `backend/pyproject.toml` (and `backend/uv.lock`) as the only dependency source of truth.

## Endpoints (Minimal)

| Method | Path                        | Purpose                     |
|--------|-----------------------------|-----------------------------|
| GET    | `/api/config`               | Bootstrap config + rate     |
| POST   | `/webrtc/offer`             | Start WebRTC session        |
| POST   | `/webrtc/answer/{id}`       | Browser posts answer        |
| POST   | `/webrtc/ice/{id}`          | ICE candidates              |
| GET    | `/webrtc/session/{id}`      | Poll for answer             |
| POST   | `/webrtc/telemetry`         | REST fallback ingestion     |
| GET    | `/webrtc/last-telemetry`    | Latest telemetry packet     |

All legacy `/api/platform`, `/api/camera`, and `/api/state` endpoints have been removed.