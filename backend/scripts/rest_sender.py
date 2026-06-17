# backend/scripts/rest_sender.py
"""
Simple dev telemetry sender (REST fallback).

1km radius orbit at 1000m altitude around Central Park.
Camera always points at the center of the circle.
"""

import asyncio
import json
import math
import os
import time
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

BACKEND = "http://127.0.0.1:9001"
load_dotenv(Path(__file__).parent.parent / ".env")
HZ = float(os.getenv("TELEMETRY_HZ", "20"))
INTERVAL = 1.0 / max(HZ, 1)

# === 1km orbit around Central Park ===
CENTER_LAT = 40.7829
CENTER_LON = -73.9654
RADIUS_METERS = 1000.0
ALTITUDE = 1000.0
ORBIT_PERIOD = 60.0


def _meters_to_degrees(lat: float, radius_m: float):
    lat_rad = math.radians(lat)
    return radius_m / 111132.0, radius_m / (111132.0 * math.cos(lat_rad))


def get_current_telemetry() -> dict:
    t = time.time()
    angle = (t / ORBIT_PERIOD) * 2 * math.pi

    dlat, dlon = _meters_to_degrees(CENTER_LAT, RADIUS_METERS)

    plat_lat = CENTER_LAT + math.sin(angle) * dlat
    plat_lon = CENTER_LON + math.cos(angle) * dlon
    plat_yaw = math.degrees(angle + math.pi / 2) % 360.0

    # Camera always looks at center
    d_lat = CENTER_LAT - plat_lat
    d_lon = CENTER_LON - plat_lon
    target_bearing = math.degrees(math.atan2(d_lon, d_lat)) % 360.0
    mount_yaw = (target_bearing - plat_yaw + 180.0) % 360.0 - 180.0

    return {
        "platform": {
            "lat": round(plat_lat, 6),
            "lon": round(plat_lon, 6),
            "alt": ALTITUDE,
            "roll": 0.0,
            "pitch": 0.0,
            "yaw": round(plat_yaw, 1),
        },
        "mount1": {"roll": 0.0, "pitch": -55.0, "yaw": round(mount_yaw, 1)},
        "mount2": {"roll": 0.0, "pitch": 0.0, "yaw": 0.0},
        "camera": {"fov": 65.0, "mode": 0.0},
        "aux": {f"aux_{i:02d}": 0.0 for i in range(10)},
    }


async def run():
    async with aiohttp.ClientSession() as http:
        print(f"[sender] 1km orbit @ {HZ} Hz (REST fallback)")
        while True:
            pkt = get_current_telemetry()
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