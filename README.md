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

## Optional Extensions (future)

- Add your own hillshaded or terrain-colored imagery layers from public DEMs
- Overlay vector tiles from OpenMapTiles self-hosted OSM data (roads, labels, building footprints)
- Load your self-generated extruded 3D buildings on top of terrain as separate `Cesium3DTileset`

Keep this repo clean by only adding things that stay free and OSM-derived.

## Structure

- `backend/main.py` — serves config with only `CESIUM_ION_TOKEN` + default camera
- `frontend/` — tiny static Cesium viewer
- `.env.example` — copy this to `.env` (the only secret for terrain)

## Contributing / Cleanup Philosophy

This repo is intentionally stripped to the essentials you asked for:
> "free 3d terrain open street map layers"

Any MapTiler, custom 3D buildings, or application-specific features have been removed.

