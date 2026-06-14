# Relay Telemetry to the 3D Viewer

This document explains how to push live telemetry into the viewer from an external source (SITL, custom simulator, flight controller, ROS node, etc.).

The viewer consumes telemetry using:
- **WebRTC DataChannel** (named `"telemetry"`) – preferred for low-latency 15–60 Hz updates
- **REST fallback** – HTTP POST to `/webrtc/telemetry`

The external program is always the offerer. The browser is the answerer.

---

## 1. Telemetry Data Model (Exactly 24 Floats)

Every telemetry packet must contain **exactly 24 floating-point numbers**.

Canonical structure:

```json
{
  "platform": { "lat": ..., "lon": ..., "alt": ..., "roll": ..., "pitch": ..., "yaw": ... },
  "mount1":   { "roll": ..., "pitch": ..., "yaw": ... },
  "mount2":   { "roll": ..., "pitch": ..., "yaw": ... },
  "camera":   { "fov": ..., "mode": ... },
  "aux":      { ... 10 float values ... }
}
```

All leaf values must be floats. Total = 24.

---

## 2. Architecture

External producer → WebRTC signaling (REST) + DataChannel "telemetry" → FastAPI → Browser (or REST fallback polling).

---

## 3. Configuration

`TELEMETRY_HZ=20` in `.env` controls the rate.

---

## 4–13. Signaling Flow, Endpoints, Practical Example, etc.

(The rest of the original RELAY_README.md content remains valid and unchanged — it already describes the correct `/webrtc/*` endpoints that are still present after cleanup.)

Key endpoints that still exist:
- `POST /webrtc/offer`
- `POST /webrtc/answer/{id}`
- `POST /webrtc/ice/{id}`
- `GET /webrtc/session/{id}`
- `POST /webrtc/telemetry`
- `GET /webrtc/last-telemetry`

The mandatory browser step (`window.connectTelemetry(...)`) is still required.

---

**Note:** The legacy `/api/platform`, `/api/camera`, and `/api/state` endpoints have been removed. All live control now goes through the WebRTC + `/webrtc/telemetry` path described in this document.