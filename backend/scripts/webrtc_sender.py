# backend/scripts/webrtc_sender.py
"""
WebRTC telemetry sender (for low-latency testing).

This one uses the DataChannel. You will still need to run
window.connectTelemetry("...") in the browser console after starting it.
"""

import asyncio
import json
import os
import time
from pathlib import Path

import aiohttp
from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection
from dotenv import load_dotenv

BACKEND = "http://127.0.0.1:9001"
load_dotenv(Path(__file__).parent.parent / ".env")
HZ = float(os.getenv("TELEMETRY_HZ", "20"))
INTERVAL = 1.0 / max(HZ, 1)


def make_packet(t: float) -> dict:
    return {
        "platform": {
            "lat": 40.7128 + ((t * 0.0003) % 0.008),
            "lon": -74.0060,
            "alt": 160.0,
            "roll": 0.0,
            "pitch": 1.5,
            "yaw": (t * 25) % 360,
        },
        "mount1": {"roll": 0.0, "pitch": -50.0, "yaw": 0.0},
        "mount2": {"roll": 0.0, "pitch": 0.0, "yaw": 0.0},
        "camera": {"fov": 65.0, "mode": 0.0},
        "aux": {f"aux_{i:02d}": 0.0 for i in range(10)},
    }


async def run():
    async with aiohttp.ClientSession() as http:
        pc = RTCPeerConnection(
            configuration=RTCConfiguration(
                iceServers=[RTCIceServer(urls=["stun:stun.l.google.com:19302"])]
            )
        )
        channel = pc.createDataChannel("telemetry")

        session_id_ref = {"id": None}

        @pc.on("icecandidate")
        async def on_ice(event):
            if event.candidate and session_id_ref["id"]:
                await http.post(f"{BACKEND}/webrtc/ice/{session_id_ref['id']}",
                                json={"candidates": [event.candidate.to_json()]})

        offer = await pc.createOffer()
        await pc.setLocalDescription(offer)

        resp = await http.post(f"{BACKEND}/webrtc/offer", json={"sdp": offer.sdp})
        sid = (await resp.json())["session_id"]
        session_id_ref["id"] = sid

        print("\n" + "=" * 50)
        print(f"SESSION ID = {sid}")
        print(f"Run in browser console: window.connectTelemetry('{sid}')")
        print("=" * 50 + "\n")

        async def sender():
            while True:
                pkt = make_packet(time.time())
                # Always keep REST fallback alive
                await http.post(f"{BACKEND}/webrtc/telemetry", json=pkt)
                if channel.readyState == "open":
                    channel.send(json.dumps(pkt))
                await asyncio.sleep(INTERVAL)

        asyncio.create_task(sender())
        await asyncio.Future()  # keep running


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("stopped")