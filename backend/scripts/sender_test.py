#!/usr/bin/env python3
"""
Test sender: 360° Orbit around New York City / Central Park

Simulates a drone flying a smooth circular orbit around Central Park
while keeping the camera (mount1) pointed at the center of the park.

This uses the same WebRTC DataChannel + signaling as the main sender,
so it works with the current frontend (window.connectTelemetry).

Usage (from backend/ directory):
    uv run python scripts/sender_test.py

It will print a session_id that you paste into the browser console.
"""

import asyncio
import json
import math
import time
from typing import Optional

import aiohttp
from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCDataChannel

BACKEND_URL = "http://127.0.0.1:9001"

# ===================== ORBIT PARAMETERS =====================
# Center: Central Park, New York
CENTER_LAT = 40.7829
CENTER_LON = -73.9654

ORBIT_RADIUS_METERS = 950.0          # ~950m radius for a nice visible circle
ORBIT_ALTITUDE = 165.0               # meters
ORBIT_PERIOD_SECONDS = 38.0          # time for one full 360° orbit (demo-friendly)

# Camera look angle (relative)
BASE_CAMERA_PITCH = -58.0            # looking quite down at the park
CAMERA_PITCH_VARIATION = 6.0         # gentle oscillation

# Platform motion feel
PLATFORM_PITCH = 1.5
PLATFORM_ROLL_AMPLITUDE = 6.0


def _meters_to_degrees(lat: float, radius_m: float):
    """Approximate conversion from meters to degrees at a given latitude."""
    lat_rad = math.radians(lat)
    meters_per_deg_lat = 111132.0
    meters_per_deg_lon = 111132.0 * math.cos(lat_rad)
    return radius_m / meters_per_deg_lat, radius_m / meters_per_deg_lon


def get_current_telemetry() -> dict:
    """
    Returns telemetry simulating a drone orbiting Central Park
    with the camera focused on the park.
    """
    t = time.time()
    angle = (t / ORBIT_PERIOD_SECONDS) * 2 * math.pi   # radians, increases with time

    # --- Platform position (circular orbit) ---
    dlat, dlon = _meters_to_degrees(CENTER_LAT, ORBIT_RADIUS_METERS)

    plat_lat = CENTER_LAT + math.sin(angle) * dlat
    plat_lon = CENTER_LON + math.cos(angle) * dlon
    plat_alt = ORBIT_ALTITUDE

    # Platform yaw = heading of travel (tangent to the circle)
    # Direction of motion is angle + 90° (counter-clockwise orbit)
    plat_yaw = math.degrees(angle + math.pi / 2) % 360.0

    # Slight body motion for visual interest
    plat_pitch = PLATFORM_PITCH + 1.2 * math.sin(angle * 1.7)
    plat_roll = PLATFORM_ROLL_AMPLITUDE * math.sin(angle * 2.3)

    # --- Keep camera (mount1) pointed at Central Park center ---
    # Compute absolute bearing we want the camera to point
    d_lat = CENTER_LAT - plat_lat
    d_lon = CENTER_LON - plat_lon
    target_bearing = math.degrees(math.atan2(d_lon, d_lat)) % 360.0

    # Relative yaw = what we add to platform yaw so total points at center
    # We want (plat_yaw + mount_yaw) ≈ target_bearing
    mount_yaw = (target_bearing - plat_yaw + 180.0) % 360.0 - 180.0   # -180..180 range

    # Camera pitch looking down at the park (with a little life)
    mount_pitch = BASE_CAMERA_PITCH + CAMERA_PITCH_VARIATION * math.sin(angle * 0.9)
    mount_roll = 0.0

    return {
        "platform": {
            "lat": round(plat_lat, 6),
            "lon": round(plat_lon, 6),
            "alt": round(plat_alt, 1),
            "roll": round(plat_roll, 1),
            "pitch": round(plat_pitch, 1),
            "yaw": round(plat_yaw, 1),
        },
        "mount1": {
            "roll": round(mount_roll, 1),
            "pitch": round(mount_pitch, 1),
            "yaw": round(mount_yaw, 1),
        },
        "mount2": None,
        "camera": {
            "fov": 62.0,
            "mode": 0,
        },
        "aux": {
            "orbit_angle_deg": round(math.degrees(angle) % 360, 1),
            "target": "central_park",
        },
    }


# ===================== REST SIGNALING HELPERS (same as main sender) =====================

async def post_offer(session: aiohttp.ClientSession, sdp: str) -> str:
    resp = await session.post(
        f"{BACKEND_URL}/webrtc/offer",
        json={"sdp": sdp, "type": "offer"},
    )
    data = await resp.json()
    return data["session_id"]


async def post_ice(session: aiohttp.ClientSession, session_id: str, candidate: dict):
    await session.post(
        f"{BACKEND_URL}/webrtc/ice/{session_id}",
        json={"candidates": [candidate]},
    )


async def poll_session(session: aiohttp.ClientSession, session_id: str, timeout: float = 30.0) -> Optional[dict]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = await session.get(f"{BACKEND_URL}/webrtc/session/{session_id}")
        data = await resp.json()
        if data.get("answer"):
            return data
        await asyncio.sleep(0.4)
    return None


async def send_legacy_update(http: aiohttp.ClientSession, tele: dict):
    """Drive the old /api/platform + /api/camera so the default legacy polling in the viewer sees movement."""
    p = tele["platform"]
    m = tele.get("mount1") or {}

    # Map new telemetry → old platform format
    platform_legacy = {
        "latitude": p["lat"],
        "longitude": p["lon"],
        "height": p["alt"],
        "heading": p["yaw"],
        "pitch": p["pitch"],
        "roll": p["roll"],
    }

    # Map to old relative camera format
    camera_legacy = {
        "pitch": m.get("pitch", -55),
        "heading": m.get("yaw", 0),
        "roll": m.get("roll", 0),
        "offset_down": 0.4,
    }

    try:
        await http.patch(f"{BACKEND_URL}/api/platform", json=platform_legacy)
        await http.patch(f"{BACKEND_URL}/api/camera", json=camera_legacy)
    except Exception:
        pass


# ===================== MAIN SENDER =====================

async def run_sender():
    print("[orbit_sender] Starting Central Park orbit simulation...")
    print(f"[orbit_sender] Target: circling Central Park at {ORBIT_RADIUS_METERS}m radius, {ORBIT_ALTITUDE}m altitude")
    print(f"[orbit_sender] Full orbit every {ORBIT_PERIOD_SECONDS:.0f} seconds")

    async with aiohttp.ClientSession() as http:
        pc = RTCPeerConnection(
            configuration=RTCConfiguration(
                iceServers=[RTCIceServer(urls=["stun:stun.l.google.com:19302"])]
            )
        )

        channel: RTCDataChannel = pc.createDataChannel("telemetry", ordered=True)

        @channel.on("open")
        def on_open():
            print("[orbit_sender] >>> DataChannel 'telemetry' OPEN. Orbit telemetry streaming.")

        @channel.on("close")
        def on_close():
            print("[orbit_sender] DataChannel closed")

        session_id_ref = {"id": None}

        @pc.on("icecandidate")
        async def on_icecandidate(event):
            if event.candidate and session_id_ref["id"]:
                try:
                    cand = event.candidate.to_json() if hasattr(event.candidate, "to_json") else dict(event.candidate)
                    await post_ice(http, session_id_ref["id"], cand)
                except Exception as e:
                    print("[orbit_sender] ICE warning:", e)

        # Create and send offer
        offer = await pc.createOffer()
        await pc.setLocalDescription(offer)

        session_id = await post_offer(http, pc.localDescription.sdp)
        session_id_ref["id"] = session_id

        print("\n" + "=" * 50)
        print(f"[orbit_sender] SESSION ID = {session_id}")
        print("For full WebRTC (high rate): In browser console run:")
        print(f"    window.connectTelemetry('{session_id}')")
        print("For quick movement via legacy polling (works without console call):")
        print("    Just watch the viewer — this script now also updates /api/platform + /api/camera")
        print("=" * 50 + "\n")

        # === Always send legacy + fallback telemetry immediately ===
        # This makes the default viewer polling show movement even without calling connectTelemetry.
        async def telemetry_sender():
            send_counter = 0
            while True:
                try:
                    telemetry = get_current_telemetry()

                    # 1. Legacy path — default viewer polling (every 1.1s) will pick this up
                    await send_legacy_update(http, telemetry)

                    # 2. New telemetry REST fallback
                    if send_counter % 60 == 0:
                        await http.post(f"{BACKEND_URL}/webrtc/telemetry", json=telemetry)

                    # 3. If DataChannel is ready, send over it too
                    if channel.readyState == "open":
                        channel.send(json.dumps(telemetry))

                    send_counter += 1
                    if send_counter % 40 == 0:
                        print(f"[orbit_sender] Sent {send_counter} updates. yaw={telemetry['platform']['yaw']:.1f}° mount_yaw={telemetry.get('mount1',{}).get('yaw',0):.1f}°")

                except Exception as e:
                    print("[orbit_sender] send error:", e)

                await asyncio.sleep(0.12)  # ~8 Hz updates — good for demo

        # Start background sending right away
        asyncio.create_task(telemetry_sender())

        # === Optional WebRTC DataChannel part (non-blocking) ===
        print("[orbit_sender] Waiting up to 30s for browser to connect via WebRTC (optional for better rate)...")

        try:
            remote = await asyncio.wait_for(poll_session(http, session_id), timeout=30.0)
            if remote and remote.get("answer"):
                await pc.setRemoteDescription({"sdp": remote["answer"], "type": "answer"})
                print("[orbit_sender] WebRTC connected! Now sending over DataChannel too.")
            else:
                print("[orbit_sender] No WebRTC answer — still sending via legacy + REST fallback.")
        except asyncio.TimeoutError:
            print("[orbit_sender] WebRTC wait timed out — movement should still work via legacy polling.")


if __name__ == "__main__":
    try:
        asyncio.run(run_sender())
    except KeyboardInterrupt:
        print("\n[orbit_sender] Stopped by user")
