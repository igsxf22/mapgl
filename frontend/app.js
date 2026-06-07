fetch("/api/config")
  .then(r => r.json())
  .then((config) => {
    console.log("[Cesium] Config loaded", config);

    const ionToken = (config.cesiumIonToken || "").trim();
    if (ionToken) {
      Cesium.Ion.defaultAccessToken = ionToken;
    }

    const viewer = new Cesium.Viewer("cesiumContainer", {
      baseLayerPicker: false,
      geocoder: false,
      homeButton: false,
      sceneModePicker: false,
      navigationHelpButton: false,
      animation: false,
      timeline: false,
      fullscreenButton: true,
      requestRenderMode: true,
      terrain: ionToken ? Cesium.Terrain.fromWorldTerrain() : undefined,
    });

    // Always use free OpenStreetMap raster tiles (no API key required)
    viewer.imageryLayers.removeAll();
    viewer.imageryLayers.addImageryProvider(
      new Cesium.OpenStreetMapImageryProvider({
        url: "https://tile.openstreetmap.org/",
      })
    );

    if (!ionToken) {
      console.log(
        "%c[Free 3D Terrain] No CESIUM_ION_TOKEN provided. Using smooth ellipsoid (no real elevation/terrain). " +
        "Get a free token at https://cesium.com/ion/ for global World Terrain.",
        "color: #c80"
      );
    } else {
      console.log("[Free 3D Terrain] Using Cesium World Terrain from Ion (free tier allowed)");
    }

    // === Platform + relative Camera model ===
    // Try the combined /api/state endpoint if present (added for convenience).
    // Live control continues to use the separate /api/platform + /api/camera endpoints.
    let currentPlatform = config.platform || config.defaultView || {};
    let currentCamera = config.camera || {};

    // If the new combined state endpoint was used on initial load, pick them up.
    if (config.effective) {
        // effective is pre-composed for convenience (see backend compose_effective_view)
        currentPlatform = config.platform || currentPlatform;
        currentCamera = config.camera || currentCamera;
    }

    /**
     * Compose an absolute view for Cesium from platform + relative camera.
     *
     * Rotations are correctly combined (additive).
     * Position offsets use a deliberately simplified approximation (only affects height).
     *
     * See README "Camera Offset Orientation Math" section for the proper way
     * to rotate (offset_forward, offset_right, offset_down) using platform attitude.
     */
    function composeAbsoluteView(platform, cam) {
      if (!platform) return null;

      const p = platform;
      const c = cam || {};

      const absLat = p.latitude;
      const absLon = p.longitude;

      // === SIMPLIFIED OFFSET (current behavior) ===
      // Only subtracts the down component from height.
      // This is "good enough" for the default 30 cm offset when the platform
      // is roughly level and the camera is looking generally downward.
      const downOffset = (c.offset_down ?? 0.3) || 0;
      const absHeight = p.height - downOffset;

      // Relative rotations (this part is correct)
      const absHeading = (p.heading ?? 0) + (c.heading ?? 0);
      const absPitch = (p.pitch ?? 0) + (c.pitch ?? -30);
      const absRoll = (p.roll ?? 0) + (c.roll ?? 0);

      return {
        latitude: absLat,
        longitude: absLon,
        height: absHeight,
        heading: absHeading,
        pitch: absPitch,
        roll: absRoll,
      };
    }

    function applyView(platform, cam) {
      const abs = composeAbsoluteView(platform, cam);
      if (!abs) return;

      const key = JSON.stringify({ p: platform, c: cam });
      if (key === window._lastViewKey) return; // no change
      window._lastViewKey = key;

      viewer.camera.flyTo({
        destination: Cesium.Cartesian3.fromDegrees(
          abs.longitude,
          abs.latitude,
          abs.height
        ),
        orientation: {
          heading: Cesium.Math.toRadians(abs.heading ?? 0),
          pitch: Cesium.Math.toRadians(abs.pitch ?? -30),
          roll: Cesium.Math.toRadians(abs.roll ?? 0),
        },
        duration: 1.8,
      });
    }

    // Initial flyTo using the new platform + camera model
    applyView(currentPlatform, currentCamera);

    // === Live polling for both platform and camera (separate endpoints as requested) ===
    async function pollState() {
      try {
        const [platRes, camRes] = await Promise.all([
          fetch("/api/platform", { cache: "no-store" }),
          fetch("/api/camera", { cache: "no-store" }),
        ]);
        if (!platRes.ok || !camRes.ok) return;

        const latestPlatform = await platRes.json();
        const latestCamera = await camRes.json();

        currentPlatform = latestPlatform;
        currentCamera = latestCamera;
        applyView(latestPlatform, latestCamera);
      } catch (e) {
        // silent (network blips are fine)
      }
    }

    function startPolling() {
      setInterval(pollState, 1100);
    }
    startPolling();

    // Expose helpers for console / external control
    window.cesiumViewer = viewer;
    window.composeAbsoluteView = composeAbsoluteView;
    window.applyView = applyView;

    // Backward-compat helper name: accepts a relative camera patch or full platform+camera
    window.flyToCamera = (data) => {
      if (data && (data.latitude !== undefined || data.longitude !== undefined)) {
        // Someone passed absolute-style data → treat as platform update for convenience
        currentPlatform = { ...currentPlatform, ...data };
        applyView(currentPlatform, currentCamera);
      } else {
        applyView(currentPlatform, { ...currentCamera, ...data });
      }
    };

    console.log("[Platform + Camera] Model active. Platform carries absolute position + attitude; camera is relative.");
    console.log("Initial state can come from /api/state, /api/config, or separate platform+camera.");
    console.log("Live control: PATCH /api/platform + /api/camera  (recommended)");
    console.log("Helpers: window.applyView(p, c), window.composeAbsoluteView(p, c)");
  })
  .catch(console.error);
