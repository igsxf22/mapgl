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

Recommended sender: `backend/scripts/sender_test.py`

In the browser console after starting the sender:
```js
window.connectTelemetry("your-session-id-here")
```

## Configuration

- `CESIUM_ION_TOKEN` — optional (for real 3D terrain)
- `TELEMETRY_HZ` — controls update rate for both DataChannel and REST fallback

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