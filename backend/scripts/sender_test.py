#!/usr/bin/env python3
"""
Test sender: 360° Orbit around New York City / Central Park (WebRTC-only)

Simulates a drone flying a smooth circular orbit around Central Park
while keeping the camera (mount1) pointed at the center of the park.

Rate is controlled via TELEMETRY_HZ in your .env (default 20 Hz).

Usage (from backend/ directory):
    uv run python scripts/sender_test.py

Then in the browser console run the printed `window.connectTelemetry(...)` line
for lowest-latency updates.
"""

import asyncio
import json
import math
import os
import time
from typing import Optional
from pathlib import Path

import aiohttp
from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCDataChannel
from dotenv import load_dotenv

BACKEND_URL = "http://127.0.0.1:9001"

# Load .env so we can configure the telemetry rate from the project .env
load_dotenv()
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# Target update rate for the orbit demo (Hz).
# Set TELEMETRY_HZ=20 (or 30, 15, etc.) in your .env
TELEMETRY_HZ = float(os.getenv("TELEMETRY_HZ", "20"))
UPDATE_INTERVAL = 1.0 / TELEMETRY_HZ if TELEMETRY_HZ > 0 else 0.05


def _log_rate():
    print(f"[orbit_sender] TELEMETRY_HZ from .env (or default) = {TELEMETRY_HZ:.1f}")
    print(f"[orbit_sender] UPDATE_INTERVAL = {UPDATE_INTERVAL*1000:.0f} ms  → posting every tick to both DataChannel and /webrtc/telemetry")

# ===================== ORBIT PARAMETERS =====================
# Center: Central Park, New York
CENTER_LAT = 40.7829
CENTER_LON = -73.9654

ORBIT_RADIUS_METERS = 950.0          # pure constant circle — simple test only
ORBIT_ALTITUDE = 180.0
ORBIT_PERIOD_SECONDS = 120.0         # slow steady orbit (adjust only if you want visibly faster circling)

# Camera look angle (relative) — completely fixed, zero variance as requested
BASE_CAMERA_PITCH = -60.0
CAMERA_PITCH_VARIATION = 0.0

# Platform — completely fixed, zero motion "feel" or realism
PLATFORM_PITCH = 0.0
PLATFORM_ROLL_AMPLITUDE = 0.0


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

    # Pure fixed values — no sin, no "life", no variance (plain test only)
    plat_pitch = PLATFORM_PITCH
    plat_roll = PLATFORM_ROLL_AMPLITUDE

    # --- Keep camera (mount1) pointed at Central Park center (predictable) ---
    d_lat = CENTER_LAT - plat_lat
    d_lon = CENTER_LON - plat_lon
    target_bearing = math.degrees(math.atan2(d_lon, d_lat)) % 360.0

    # Relative yaw adjustment to point camera at center (this one must vary or the camera won't track)
    mount_yaw = (target_bearing - plat_yaw + 180.0) % 360.0 - 180.0

    mount_pitch = BASE_CAMERA_PITCH
    mount_roll = 0.0

    # Build aux with only floats so that the full packet has exactly 24 floats:
    #   platform=6 + mount1=3 + mount2=3 + camera=2 + aux=10  → 24
    aux = {
        "orbit_angle_deg": round(math.degrees(angle) % 360, 1),
    }
    # pad with generic aux floats until we hit 24 total floats in the message
    for i in range(9):
        aux[f"aux_{i:02d}"] = 0.0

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
        "mount2": {
            "roll": 0.0,
            "pitch": 0.0,
            "yaw": 0.0,
        },
        "camera": {
            "fov": 62.0,
            "mode": 0.0,
        },
        "aux": aux,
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


# (legacy send_legacy_update removed – pure WebRTC now)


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
        print("To get real-time updates via WebRTC DataChannel (rate controlled by TELEMETRY_HZ):")
        print(f"    window.connectTelemetry('{session_id}')")
        print("The script posts every tick to /webrtc/telemetry (usable via the frontend REST fallback).")
        print("=" * 50 + "\n")

        _log_rate()

        async def telemetry_sender():
            send_counter = 0
            while True:
                try:
                    telemetry = get_current_telemetry()

                    # Always update the REST fallback (for people who haven't clicked connect yet)
                    await http.post(f"{BACKEND_URL}/webrtc/telemetry", json=telemetry)

                    # Preferred real-time path: DataChannel (20 Hz)
                    if channel.readyState == "open":
                        channel.send(json.dumps(telemetry))

                    send_counter += 1
                    if send_counter % int(TELEMETRY_HZ * 2) == 0:
                        print(f"[orbit_sender] sent {send_counter} updates @ {TELEMETRY_HZ:.1f} Hz (24-float packet)")

                except Exception as e:
                    print("[orbit_sender] send error:", e)

                await asyncio.sleep(UPDATE_INTERVAL)

        # Start background sending right away
        asyncio.create_task(telemetry_sender())

        # Wait for browser to complete the WebRTC handshake
        print("[orbit_sender] Waiting up to 30s for browser to call connectTelemetry()...")

        try:
            remote = await asyncio.wait_for(poll_session(http, session_id), timeout=30.0)
            if remote and remote.get("answer"):
                await pc.setRemoteDescription({"sdp": remote["answer"], "type": "answer"})
                print("[orbit_sender] WebRTC DataChannel connected — sending at configured rate.")
            else:
                print("[orbit_sender] No DataChannel yet — REST fallback will be used.")
        except asyncio.TimeoutError:
            print("[orbit_sender] WebRTC connection not established (REST fallback will be used).")


if __name__ == "__main__":
    try:
        asyncio.run(run_sender())
    except KeyboardInterrupt:
        print("\n[orbit_sender] Stopped by user")
