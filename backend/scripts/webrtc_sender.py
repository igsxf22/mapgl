#!/usr/bin/env python3
"""
Phase 1 WebRTC telemetry sender (aiortc + REST signaling).

This script acts as the external producer:
- Generates TelemetryMessage-shaped data (platform + mounts + camera)
- Uses aiortc to open a DataChannel named "telemetry"
- Uses the backend's minimal REST signaling (/webrtc/offer, /answer, /ice) to negotiate
- Periodically sends the current telemetry dict as JSON over the DataChannel

For now it generates synthetic data. You can later wire real values (drone SDK, MAVLink, etc.)
into the `get_current_telemetry()` function.

Run from inside the backend folder (after `uv sync`):

    uv run python scripts/webrtc_sender.py
"""

import asyncio
import json
import time
import uuid
from typing import Optional

import aiohttp
from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCDataChannel

BACKEND_URL = "http://127.0.0.1:9001"


# ============================================
# Telemetry generator (replace this with real data source)
# ============================================

def get_current_telemetry() -> dict:
    """
    Return a full telemetry packet matching the backend TelemetryMessage shape.
    Values are example / synthetic for now.
    """
    t = time.time()
    # Simple circling example
    lat = 40.7128 + 0.0005 * (1 + 0.3 * (t % 60))
    lon = -74.0060 + 0.001 * (0.5 * (t % 30))

    return {
        "platform": {
            "lat": lat,
            "lon": lon,
            "alt": 150.0 + 5 * (t % 8),
            "roll": 2.0 * (t % 5),
            "pitch": -1.5 + 0.8 * (t % 4),
            "yaw": (t * 8) % 360,
        },
        "mount1": {
            "roll": 0.0,
            "pitch": -45.0,
            "yaw": 0.0,
        },
        "mount2": None,  # or provide a second mount if needed
        "camera": {
            "fov": 65.0 + 1.0 * (t % 2),
            "mode": 0,
        },
        "aux": {
            "aux1": 23,
            "trigger": (int(t) % 5) == 0,
        },
    }


# ============================================
# Signaling helpers (REST)
# ============================================

async def post_offer(session: aiohttp.ClientSession, sdp: str) -> str:
    resp = await session.post(
        f"{BACKEND_URL}/webrtc/offer",
        json={"sdp": sdp, "type": "offer"},
    )
    data = await resp.json()
    return data["session_id"]


async def post_answer(session: aiohttp.ClientSession, session_id: str, sdp: str):
    await session.post(
        f"{BACKEND_URL}/webrtc/answer/{session_id}",
        json={"sdp": sdp},
    )


async def post_ice(session: aiohttp.ClientSession, session_id: str, candidate: dict):
    await session.post(
        f"{BACKEND_URL}/webrtc/ice/{session_id}",
        json={"candidates": [candidate]},
    )


async def poll_session(session: aiohttp.ClientSession, session_id: str, timeout: float = 20.0) -> Optional[dict]:
    """Poll until we have at least an answer."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = await session.get(f"{BACKEND_URL}/webrtc/session/{session_id}")
        data = await resp.json()
        if data.get("answer"):
            return data
        await asyncio.sleep(0.4)
    return None


# ============================================
# Main WebRTC sender
# ============================================

async def run_sender():
    print("[sender] starting on", BACKEND_URL)

    async with aiohttp.ClientSession() as http:
        # Create peer connection (offerer side) with a public STUN server
        pc = RTCPeerConnection(
            configuration=RTCConfiguration(
                iceServers=[RTCIceServer(urls=["stun:stun.l.google.com:19302"])]
            )
        )

        # Create the data channel we will use for telemetry
        channel: RTCDataChannel = pc.createDataChannel("telemetry", ordered=True)

        @channel.on("open")
        def on_open():
            print("[sender] >>> DataChannel 'telemetry' is OPEN. Sending live telemetry now.")

        @channel.on("close")
        def on_close():
            print("[sender] DataChannel closed")

        # Placeholder so the ice callback can reference the session id even if candidates arrive early
        session_id_ref = {"id": None}

        # Forward local ICE candidates to the signaling server as soon as we discover them
        @pc.on("icecandidate")
        async def on_icecandidate(event):
            if event.candidate and session_id_ref["id"]:
                try:
                    cand = event.candidate.to_json() if hasattr(event.candidate, "to_json") else dict(event.candidate)
                    await post_ice(http, session_id_ref["id"], cand)
                except Exception as e:
                    print("[sender] ICE post warning:", e)

        # ---- Offer / signaling dance ----
        offer = await pc.createOffer()
        await pc.setLocalDescription(offer)

        print("[sender] creating offer and registering with signaling server...")
        session_id = await post_offer(http, pc.localDescription.sdp)
        session_id_ref["id"] = session_id
        print(f"\n====================")
        print(f"[sender] SESSION ID = {session_id}")
        print(f"Run in browser console:")
        print(f"  window.connectTelemetry('{session_id}')")
        print(f"====================\n")

        # Wait for the other side (usually the browser) to post an answer
        print("[sender] waiting for answer from browser ...")
        remote = await poll_session(http, session_id, timeout=30.0)
        if not remote or not remote.get("answer"):
            print("[sender] ERROR: no answer received in time. Did you call connectTelemetry in the browser?")
            await pc.close()
            return

        # Set the remote answer description
        answer = remote["answer"]
        await pc.setRemoteDescription(
            {"sdp": answer, "type": "answer"}
        )

        print("[sender] remote answer received. ICE negotiation in progress...")

        # ---- Telemetry loop ----
        print("[sender] entering telemetry loop (sending every ~100ms via DataChannel) ...")
        send_counter = 0
        try:
            while True:
                if channel.readyState == "open":
                    telemetry = get_current_telemetry()
                    channel.send(json.dumps(telemetry))
                    send_counter += 1

                    # Fall back to REST every ~5 seconds so you have data even if DataChannel is flaky
                    if send_counter % 50 == 0:
                        try:
                            await http.post(f"{BACKEND_URL}/webrtc/telemetry", json=telemetry)
                        except Exception:
                            pass

                    if send_counter % 100 == 0:
                        print(f"[sender] sent {send_counter} telemetry packets over DataChannel")

                await asyncio.sleep(0.1)

        finally:
            print("[sender] shutting down")
            await pc.close()


if __name__ == "__main__":
    try:
        asyncio.run(run_sender())
    except KeyboardInterrupt:
        print("\n[sender] stopped by user")
