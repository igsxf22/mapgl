// Fetch config, set token, then initialize Cesium with explicit layer setup
fetch('/api/config')
  .then(response => {
    if (!response.ok) throw new Error('Config request failed');
    return response.json();
  })
  .then(async (config) => {
    console.log('[Cesium] Config loaded. Token present:', !!config.cesiumIonToken);

    const token = config.cesiumIonToken || '';
    Cesium.Ion.defaultAccessToken = token;

    // Create viewer with terrain first (do not pass deprecated imageryProvider to constructor)
    const viewer = new Cesium.Viewer('cesiumContainer', {
      terrain: Cesium.Terrain.fromWorldTerrain(),
      baseLayerPicker: false,
      geocoder: false,
      homeButton: false,
      sceneModePicker: false,
      navigationHelpButton: false,
      animation: false,
      timeline: false,
      fullscreenButton: true,
      vrButton: false,
      requestRenderMode: true   // help performance
    });

    console.log('[Cesium] Viewer created');

    // Explicitly add OpenStreetMap as the base imagery layer
    try {
      const osm = new Cesium.OpenStreetMapImageryProvider({
        url: 'https://a.tile.openstreetmap.org/'
      });
      viewer.imageryLayers.addImageryProvider(osm);
      console.log('[Cesium] OpenStreetMap imagery added');
    } catch (e) {
      console.error('[Cesium] Failed to add OSM imagery:', e);
    }

    // Add OSM 3D Buildings (requires valid Ion token)
    try {
      const buildings = await Cesium.createOsmBuildings();
      viewer.scene.primitives.add(buildings);
      console.log('[Cesium] OSM Buildings added');
    } catch (e) {
      console.error('[Cesium] Failed to load OSM Buildings (check token):', e);
    }

    // Fly to start location
    const { longitude = -74.0060, latitude = 40.7128, height = 2000 } = config.defaultView || {};
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(longitude, latitude, height),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-45),
        roll: 0.0
      }
    });

    console.log('[Cesium] Ready. If you still see blue, check browser Network tab for failed tile requests.');
  })
  .catch(error => {
    console.error('[Cesium] Initialization failed:', error);
    // Fallback basic viewer so user can at least see something
    new Cesium.Viewer('cesiumContainer');
  });
