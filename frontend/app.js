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

    const dv = config.defaultView || {};
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(
        dv.longitude || -74.006,
        dv.latitude || 40.7128,
        (dv.height || 2000) * 0.7
      ),
      orientation: {
        heading: Cesium.Math.toRadians(15),
        pitch: Cesium.Math.toRadians(-32),
        roll: 0,
      },
    });
  })
  .catch(console.error);

