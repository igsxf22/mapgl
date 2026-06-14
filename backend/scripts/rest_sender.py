# backend/scripts/sender_test.py
"""
Simple dev telemetry sender (REST fallback only).

No WebRTC, no console commands. Just runs and starts sending.
Perfect for quick testing.
"""

import asyncio
import json
import os
import time
from pathlib import Path

import aiohttp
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
        print(f"[sender] Sending telemetry at {HZ} Hz via REST fallback...")
        while True:
            pkt = make_packet(time.time())
            try:
                await http.post(f"{BACKEND}/webrtc/telemetry", json=pkt)
            except Exception as e:
                print("send error:", e)
            await asyncio.sleep(INTERVAL)


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("\nstopped")