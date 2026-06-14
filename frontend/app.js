// frontend/app.js
fetch("/api/config")
  .then(r => r.json())
  .then(async (config) => {
    console.log("[Cesium] Config loaded", config);

    const ionToken = (config.cesiumIonToken || "").trim();
    if (ionToken) {
      Cesium.Ion.defaultAccessToken = ionToken;
    }

    // Apply fixed canvas size if configured
    const container = document.getElementById("cesiumContainer");
    if (config.canvasWidth && config.canvasHeight) {
      container.style.width = config.canvasWidth + "px";
      container.style.height = config.canvasHeight + "px";
      container.style.margin = "0 auto";
      console.log(`[Canvas] Locked to ${config.canvasWidth}x${config.canvasHeight}`);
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

    // ============================================
    // Basemap Selection
    // ============================================
    viewer.imageryLayers.removeAll();

    const basemap = (config.basemap || "street").toLowerCase();

    if (basemap === "satellite" && ionToken) {
      try {
        const imageryProvider = await Cesium.IonImageryProvider.fromAssetId(2);
        viewer.imageryLayers.addImageryProvider(imageryProvider);
        console.log("%c[Basemap] Cesium Ion satellite", "color:#0a0");
      } catch (e) {
        console.error("[Basemap] Failed to load Ion imagery:", e);
      }
    } else {
      viewer.imageryLayers.addImageryProvider(
        new Cesium.UrlTemplateImageryProvider({
          url: "https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
          credit: "© OpenStreetMap contributors, © CARTO"
        })
      );
      console.log("%c[Basemap] Street map (Carto)", "color:#0a0");
    }

    // ============================================
    // Cesium OSM Buildings
    // ============================================
    if (ionToken) {
      try {
        const osmBuildings = await Cesium.createOsmBuildingsAsync();
        osmBuildings.maximumScreenSpaceError = config.buildingSSE ?? 24;
        osmBuildings.dynamicScreenSpaceError = config.buildingDynamicError ?? true;
        viewer.scene.primitives.add(osmBuildings);
        console.log("%c[Cesium] OSM Buildings loaded", "color:#0a0");
      } catch (e) {
        console.error("[Cesium] Failed to load OSM Buildings:", e);
      }
    } else {
      console.log("%c[Buildings] Skipped — add CESIUM_ION_TOKEN", "color:#c80");
    }

    // ============================================
    // Telemetry + WebRTC
    // ============================================

    function applyTelemetry(telemetry) {
      if (!telemetry || !telemetry.platform) return;

      const p = telemetry.platform;
      const m1 = telemetry.mount1 || {};

      const destination = Cesium.Cartesian3.fromDegrees(p.lon, p.lat, p.alt);
      const heading = Cesium.Math.toRadians(p.yaw + (m1.yaw || 0));
      const pitch = Cesium.Math.toRadians(p.pitch + (m1.pitch || -60));
      const roll = Cesium.Math.toRadians(p.roll + (m1.roll || 0));

      viewer.camera.setView({
        destination: destination,
        orientation: { heading, pitch, roll }
      });
    }

    window.applyTelemetry = applyTelemetry;

    let webrtcPC = null;

    window.connectTelemetry = async function connectTelemetry(sessionId) {
      if (!sessionId) return console.error("Usage: window.connectTelemetry('<session_id>')");

      webrtcPC = new RTCPeerConnection({
        iceServers: [{ urls: "stun:stun.l.google.com:19302" }]
      });

      webrtcPC.onicecandidate = (event) => {
        if (event.candidate) {
          fetch(`/webrtc/ice/${sessionId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ candidate: event.candidate }),
          }).catch(console.warn);
        }
      };

      webrtcPC.ondatachannel = (event) => {
        const channel = event.channel;
        channel.onmessage = (ev) => {
          try { applyTelemetry(JSON.parse(ev.data)); } catch (_) {}
        };
        channel.onopen = () => window.stopRestTelemetry && window.stopRestTelemetry();
      };

      const sess = await (await fetch(`/webrtc/session/${sessionId}`)).json();
      if (!sess.offer) return;

      await webrtcPC.setRemoteDescription({ type: "offer", sdp: sess.offer });
      const answer = await webrtcPC.createAnswer();
      await webrtcPC.setLocalDescription(answer);

      await fetch(`/webrtc/answer/${sessionId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sdp: answer.sdp }),
      });
    };

    let _restInterval = null;
    window.startRestTelemetry = function (targetHz) {
      if (_restInterval) return;
      const hz = Number.isFinite(targetHz) ? targetHz : (config.telemetryHz || 20);
      const ms = Math.max(20, Math.round(1000 / hz));
      _restInterval = setInterval(async () => {
        try {
          const data = await (await fetch("/webrtc/last-telemetry")).json();
          if (data.platform) applyTelemetry(data);
        } catch (_) {}
      }, ms);
    };
    window.stopRestTelemetry = () => { clearInterval(_restInterval); _restInterval = null; };

    window.startRestTelemetry(config.telemetryHz);
    window.cesiumViewer = viewer;

    console.log("[Cesium] Ready.");
  })
  .catch(console.error);