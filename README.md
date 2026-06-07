# Free OSM 3D Terrain + OpenStreetMap Layers

A minimal FastAPI + CesiumJS viewer focused **only** on:

- Free public OpenStreetMap raster imagery layers (`tile.openstreetmap.org`)
- Optional free real 3D globe terrain via Cesium Ion (free account)

No MapTiler, no paid assets, no 3D buildings tilesets, no custom flight-path layers.

## Quick Start

```bash
# 1. copy example env (edit and add your free Ion token if you want terrain)
cp .env.example .env

cd backend
uv run main.py
```

Open http://localhost:9001

(Optional) To enable terrain:
- Put your free Cesium Ion token in `.env`
- Restart the backend
- Without a token you'll still get fully functional free OSM imagery on a smooth globe.

## Free 3D Terrain

High quality global terrain (elevation) is powered by Cesium World Terrain.

1. Sign up for a free Cesium Ion account: https://cesium.com/ion/
2. Create a new token (the "default" scopes are sufficient)
3. Copy the token into `.env` as `CESIUM_ION_TOKEN`
4. Restart the backend

Without a token the globe renders a smooth WGS84 ellipsoid (no actual terrain relief).

**Note:** There is no widely available high-quality global quantized-mesh terrain that is 100% public-domain with no signup in the Cesium ecosystem. The Ion free tier is the simplest reliable way to get real 3D terrain today using OpenStreetMap-adjacent pipelines.

## OSM Base Imagery

Always uses the free official OpenStreetMap tile server:

`https://tile.openstreetmap.org/`

## Platform + Camera API (Dynamic Control)

The backend models a **parent-child hierarchy**:

- `Platform` — the drone/aircraft/vehicle. Carries **absolute** WGS84 position (`latitude`, `longitude`, `height`) and body attitude (`heading`, `pitch`, `roll`).
- `Camera` — a sensor/gimbal **mounted on** a platform. 
  - It has **no independent** `latitude`/`longitude`/`height` (these are always inherited from the platform parent).
  - Its rotations (`pitch` / `heading` / `roll`) are **relative** to the platform's current attitude.
  - Small body-frame mounting offsets are supported (default = 30 cm down).

The user / external system is responsible for calculating and sending correct relative values. The backend does **not** perform the world-space transform.

### Platform attributes

| Field     | Type  | Description                                           | Default |
|-----------|-------|-------------------------------------------------------|---------|
| latitude  | float | Degrees north/south                                   | 40.7128 |
| longitude | float | Degrees east/west                                     | -74.006 |
| height    | float | Altitude in meters above WGS84 ellipsoid              | 120     |
| heading   | float | Yaw (degrees clockwise from North)                    | 0       |
| pitch     | float | Nose up positive (degrees)                            | 0       |
| roll      | float | Degrees                                               | 0       |

### Camera attributes

| Field           | Type   | Description                                                                 | Default |
|-----------------|--------|-----------------------------------------------------------------------------|---------|
| platform_id     | str    | Which platform this camera belongs to (future multi-platform support)       | "default" |
| offset_forward  | float  | Meters forward from platform reference point (body frame)                   | 0       |
| offset_right    | float  | Meters right from platform reference point (body frame)                     | 0       |
| offset_down     | float  | Meters down from platform reference point (body frame). **Default 30 cm**   | 0.3     |
| pitch           | float  | Relative to platform pitch (negative = looking more downward)               | -30     |
| heading         | float  | Relative to platform heading (0 = looking "forward" along platform nose)    | 0       |
| roll            | float  | Relative to platform roll                                                   | 0       |
| zoom            | float? | Optional convenience level (frontend use only)                              | null    |

**Body frame convention (recommended):** +X forward, +Y right, +Z down (FRD).

### Endpoints

```http
# Platform (absolute)
GET   /api/platform
POST  /api/platform
PATCH /api/platform

# Camera (relative to its platform)
GET   /api/camera
POST  /api/camera
PATCH /api/camera

# Combined convenience (recommended for initial loads / one-shot reads)
GET   /api/state          # returns platform + camera + a pre-composed "effective" view
```

`/api/config` also returns both `platform` and `camera` for the frontend on bootstrap.

### Example usage (cURL)

```bash
# Move the platform (drone)
curl -X PATCH http://localhost:9001/api/platform \
  -H 'Content-Type: application/json' \
  -d '{
    "latitude": 51.5074,
    "longitude": -0.1278,
    "height": 95,
    "heading": 215,
    "pitch": 1.2
  }'

# Adjust the camera/gimbal relative to the platform (look left + more downward)
curl -X PATCH http://localhost:9001/api/camera \
  -H 'Content-Type: application/json' \
  -d '{
    "pitch": -58,
    "heading": -32,
    "offset_down": 0.25
  }'

# Combined read (very handy)
curl http://localhost:9001/api/state
```

The frontend seeds from the new model and exposes helpers:

```js
// Preferred
window.applyView(platformObj, cameraObj);

// Or just tweak the relative camera
window.flyToCamera({ pitch: -65, heading: 15 });
```

External systems (flight controllers, ROS, automation scripts, etc.) drive the two objects independently.

### Camera Offset Orientation Math (Important)

When you supply non-zero `offset_forward` / `offset_right` / `offset_down`, these are expressed in the **platform's body frame**.

To compute the true camera world position you must rotate the offset vector using the platform's attitude, then apply the delta to the platform's geodetic location.

**Simplified math (what the built-in helpers currently do):**

```js
// Only correct when platform is level and camera looks mostly down
const absHeight = platform.height - (camera.offset_down || 0);
```

**Proper body-frame (FRD) → NED rotation (recommended for accuracy):**

Use a ZYX rotation matrix (heading/yaw, then pitch, then roll):

```
# offset vector in body frame [forward, right, down]
# Rotate by platform attitude to get deltas in North-East-Down (NED) meters

north =  c1*c2 * fwd  +  (c1*s3 - c3*s1*s2) * right  -  (s1*c3 + c1*s2*s3) * down
east  =  s2 * fwd     +  c2*c3 * right              +  c2*s3 * down         # simplified
down  = ...

# Then convert meters to degrees (approximate):
dLat = north_m / 111132.0
dLon = east_m  / (111132.0 * Math.cos(platform.latitude * Math.PI/180))
```

For best results inside Cesium, use:

```js
const origin = Cesium.Cartesian3.fromDegrees(plat.lon, plat.lat, plat.height);
const enu = Cesium.Transforms.eastNorthUpToFixedFrame(origin);
// Rotate your body offset vector, then add the resulting Cartesian delta
```

The current built-in `composeAbsoluteView` and `/api/state` "effective" field use the simple version only. When your mounting offset or platform attitude becomes large, **calculate the final absolute position yourself** on the client side and feed the result as relative camera values (or future enhancement: send an already-computed absolute camera by agreement).

### Test / Demo Script

A ready-to-run tour that demonstrates the separation is in `scripts/animate_camera.py`.

Run it in a **separate terminal** while the backend is running:

```bash
python scripts/animate_camera.py

# Custom options
python scripts/animate_camera.py --interval 2.8 --cycles 2
python scripts/animate_camera.py --host http://localhost:9001 --list   # show waypoints
```

It independently animates the platform along a global route while occasionally changing the relative camera/gimbal angles (and even the mounting offset).

Excellent for testing live control, terrain following, or external automation bridges.

## Optional Extensions (future)

- Add your own hillshaded or terrain-colored imagery layers from public DEMs
- Overlay vector tiles from OpenMapTiles self-hosted OSM data (roads, labels, building footprints)
- Load your self-generated extruded 3D buildings on top of terrain as separate `Cesium3DTileset`

Keep this repo clean by only adding things that stay free and OSM-derived.

## Structure

- `backend/main.py` — `Platform` + `Camera` models + `/api/platform`, `/api/camera`, `/api/state`
- `frontend/` — tiny static Cesium viewer (now composes platform + relative camera)
- `scripts/animate_camera.py` — demo that drives both platform and relative camera
- `.env.example` — copy this to `.env` (the only secret for terrain)

## Combined State

`GET /api/state` returns everything in one response:

```json
{
  "platform": { ...absolute position + attitude... },
  "camera":   { ...relative rotations + mounting offsets... },
  "effective": { "latitude": ..., "longitude": ..., "heading": ... }  // convenience composition
}
```

For high-rate live control, prefer the separate `PATCH /api/platform` + `PATCH /api/camera` calls.

## Contributing / Cleanup Philosophy

This repo is intentionally stripped to the essentials you asked for:
> "free 3d terrain open street map layers"

Any MapTiler, custom 3D buildings, or application-specific features have been removed.

