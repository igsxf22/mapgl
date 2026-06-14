#!/usr/bin/env python3
"""
Test / demo script: Animate a Platform + relative Camera via the new data model.

The script now drives:
- /api/platform : absolute lat/lon/height + platform attitude (heading/pitch/roll)
- /api/camera   : relative gimbal offsets + small mounting offsets

Run from inside the `backend` directory (after `uv sync` if using uv):

    uv run python scripts/animate_camera.py

    # or without uv:
    python scripts/animate_camera.py

Requirements: None (pure stdlib)

Options:
    --host http://localhost:9001
    --interval 3.5
    --cycles 2
    --list
"""

import argparse
import json
import time
import urllib.request
import urllib.error
import sys

# Curated global tour for the *platform* (drone / aircraft / vehicle).
# The values here represent absolute world position + platform body attitude.
PLATFORM_TOUR = [
    # New York - default starting point
    {"latitude": 40.7128, "longitude": -74.0060, "height": 180, "pitch": 2, "heading": 18, "roll": 0},

    # Paris
    {"latitude": 48.8566, "longitude": 2.3522, "height": 120, "pitch": 1, "heading": 140, "roll": 0},

    # London
    {"latitude": 51.5074, "longitude": -0.1278, "height": 160, "pitch": -1, "heading": 310, "roll": 0},

    # Rio - dramatic
    {"latitude": -22.9068, "longitude": -43.1729, "height": 95, "pitch": 3, "heading": 85, "roll": 0},

    # Tokyo
    {"latitude": 35.6762, "longitude": 139.6503, "height": 210, "pitch": 0, "heading": 225, "roll": 0},

    # Sydney
    {"latitude": -33.8688, "longitude": 151.2093, "height": 130, "pitch": 2, "heading": 42, "roll": 0},

    # Grand Canyon high - great for real terrain demo
    {"latitude": 36.1069, "longitude": -112.1129, "height": 420, "pitch": 4, "heading": 175, "roll": -2},

    # Loop back
    {"latitude": 40.7128, "longitude": -74.0060, "height": 175, "pitch": 1, "heading": 355, "roll": 0},
]

# Separate relative camera (gimbal) moves that are applied at matching tour indices.
# These values are relative to the *platform's current attitude*.
CAMERA_MOVES = {
    0: {"pitch": -28, "heading": 0},        # slight forward-down
    1: {"pitch": -55, "heading": -25},      # look left and down
    2: {"pitch": -18, "heading": 35},
    3: {"pitch": -72, "heading": 0},        # nearly nadir
    4: {"pitch": -22, "heading": 160},
    5: {"pitch": -40, "heading": 12},
    6: {"pitch": -78, "heading": -5, "offset_down": 0.1},  # shallower mount for terrain
    7: {"pitch": -30, "heading": 0},
}


def patch(host: str, endpoint: str, data: dict) -> dict:
    """Send a PATCH request to either /api/platform or /api/camera."""
    url = f"{host.rstrip('/')}{endpoint}"
    body = json.dumps(data).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="PATCH",
    )

    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        print(f"  !! HTTP {e.code} on {endpoint}: {e.read().decode()}", file=sys.stderr)
    except urllib.error.URLError as e:
        print(f"  !! Connection error: {e.reason}", file=sys.stderr)
    return None


def main():
    parser = argparse.ArgumentParser(description="Animate Platform + relative Camera via API")
    parser.add_argument("--host", default="http://localhost:9001", help="Base URL of the backend")
    parser.add_argument("--interval", type=float, default=3.6, help="Seconds between updates")
    parser.add_argument("--cycles", type=int, default=0, help="Number of full tours (0 = infinite)")
    parser.add_argument("--list", action="store_true", help="Just print the tour and exit")
    args = parser.parse_args()

    if args.list:
        print("=== Platform positions ===")
        for i, p in enumerate(PLATFORM_TOUR):
            print(f"{i:2d}: {p}")
        print("\n=== Sample camera relative moves (applied at matching tour indices) ===")
        for i, c in CAMERA_MOVES.items():
            print(f"{i}: {c}")
        return

    print("=== Platform + Relative Camera Tour Animator ===")
    print(f"Target:   {args.host}")
    print(f"Interval: {args.interval}s")
    print(f"Cycles:   {'infinite' if args.cycles == 0 else args.cycles}")
    print("Platform carries absolute lat/lon/height + attitude.")
    print("Camera carries only relative gimbal + mounting offsets.\n")
    print("Press Ctrl+C to stop.\n")

    total_steps = len(PLATFORM_TOUR)
    cycle = 0

    try:
        while True:
            for i, plat_point in enumerate(PLATFORM_TOUR):
                # 1. Drive the platform (absolute position + attitude)
                plat_result = patch(args.host, "/api/platform", plat_point)

                # 2. Drive camera (relative to platform)
                cam_patch = CAMERA_MOVES.get(i, {"pitch": -35, "heading": 0})
                cam_result = patch(args.host, "/api/camera", cam_patch)

                if plat_result:
                    lat = f"{plat_result['latitude']:.4f}"
                    lon = f"{plat_result['longitude']:.4f}"
                    h = int(plat_result['height'])
                    ph = plat_result.get('pitch', 0)
                    hd = plat_result.get('heading', 0)
                    print(f"[{cycle + 1}/{args.cycles or '∞'}] {i+1}/{total_steps} "
                          f"PLATFORM → lat={lat}, lon={lon}, h={h}m  "
                          f"(plat hdg={hd:.0f}° p={ph:.0f}°)")

                if cam_result:
                    print(f"           CAMERA (relative) → pitch={cam_result.get('pitch')}, "
                          f"hdg={cam_result.get('heading')}, "
                          f"offset_down={cam_result.get('offset_down', 0.3)}m")

                time.sleep(args.interval)

            cycle += 1
            if args.cycles > 0 and cycle >= args.cycles:
                print("\nTour complete.")
                break

    except KeyboardInterrupt:
        print("\nStopped by user.")


if __name__ == "__main__":
    main()
