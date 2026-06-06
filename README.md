# WebGL Cesium Globe (Python + CesiumJS)

A minimal browser-based 3D globe using CesiumJS with free OpenStreetMap data:

- OpenStreetMap 2D imagery (no token required)
- Cesium World Terrain (free Ion tier)
- Cesium OSM Buildings 3D tiles (free Ion tier)

The backend is a tiny FastAPI application that serves the static frontend files and securely provides your Cesium Ion token via `/api/config`.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (strongly recommended)
- Python 3.12+
- A free [Cesium Ion](https://ion.cesium.com) account + access token

## Setup & Run

1. **Extract / clone** this folder.

2. Install dependencies:

   ```powershell
   cd backend
   uv pip install -r requirements.txt
   ```

3. Add your Cesium Ion token:

   ```powershell
   cd ..                       # go back to the webgl root
   copy env.example .env
   ```

   Edit the new `.env` file and insert your token:

   ```env
   CESIUM_ION_TOKEN=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
   ```

4. Start the server:

   ```powershell
   cd backend
   uv run main.py
   ```

5. Open this URL in your browser:

   ```
   http://localhost:9001
   ```

You should now see a rotatable 3D globe with OSM streets, real terrain elevation, and 3D buildings.

## Project Structure

```
webgl/
├── README.md
├── env.example
├── .gitignore
├── backend/
│   ├── main.py            # FastAPI server + static file serving
│   └── requirements.txt
└── frontend/
    ├── index.html
    └── app.js             # CesiumJS viewer initialization
```

## Running Notes

- The server runs on port **9001** by default (changeable in `backend/main.py`).
- Your Ion token never leaves the backend — the frontend only receives it at runtime.
- `.env` is gitignored. Every person you share this with will need their own free Cesium Ion token.

## Changing the Starting Location

You can edit the default camera position in two places:

- `backend/main.py` → the `defaultView` returned by `/api/config`
- `frontend/app.js` → the `flyTo` destination

## Sharing This Project

To give this to someone else so they can run it after unzipping:

1. Make sure you have a clean folder (no `.venv/` inside).
2. Recipient does the steps in "Setup & Run" above.
3. They will need to sign up for a free Cesium Ion account and put their own token in `.env`.

## Planned Enhancements

- Load your existing `waypoints.yaml` / flight paths as polylines and points
- Layer toggle (imagery / terrain / buildings)
- Click-to-fly controls
- Custom 3D tilesets
