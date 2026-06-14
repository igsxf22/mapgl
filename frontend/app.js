// frontend/app.js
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

    viewer.imageryLayers.removeAll();
    viewer.imageryLayers.addImageryProvider(
      new Cesium.OpenStreetMapImageryProvider({
        url: "https://tile.openstreetmap.org/",
      })
    );

    if (!ionToken) {
      console.log("%c[Free 3D Terrain] No CESIUM_ION_TOKEN provided. Using smooth ellipsoid.", "color: #c80");
    }

    // ============================================
    // WebRTC Telemetry Handling (Simplified)
    // ============================================

    let currentView = null;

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

      currentView = telemetry;
    }

    window.applyTelemetry = applyTelemetry;

    // ============================================
    // WebRTC Answerer
    // ============================================

    let webrtcPC = null;

    window.connectTelemetry = async function connectTelemetry(sessionId) {
      if (!sessionId) {
        console.error("Usage: window.connectTelemetry('<session_id>')");
        return;
      }

      console.log("[WebRTC] connecting as answerer for session", sessionId);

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
        console.log("[WebRTC] received DataChannel:", channel.label);

        channel.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            applyTelemetry(msg);
          } catch (err) {
            console.warn("[WebRTC] bad telemetry packet", err);
          }
        };

        channel.onopen = () => {
          console.log("%c[WebRTC] DataChannel OPEN — live telemetry active", "color:#0a0");
          if (window.stopRestTelemetry) window.stopRestTelemetry();
        };
      };

      const sessResp = await fetch(`/webrtc/session/${sessionId}`);
      const sess = await sessResp.json();

      if (!sess.offer) {
        console.error("[WebRTC] no offer found for that session.");
        return;
      }

      await webrtcPC.setRemoteDescription({ type: "offer", sdp: sess.offer });

      const answer = await webrtcPC.createAnswer();
      await webrtcPC.setLocalDescription(answer);

      await fetch(`/webrtc/answer/${sessionId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sdp: answer.sdp }),
      });

      console.log("[WebRTC] answer posted for session", sessionId);
    };

    // ============================================
    // REST Fallback Polling
    // ============================================

    let _restInterval = null;

    window.startRestTelemetry = function startRestTelemetry(targetHz) {
      if (_restInterval) return;
      const hz = Number.isFinite(targetHz) ? targetHz : (config.telemetryHz || 20);
      const intervalMs = Math.max(20, Math.round(1000 / hz));
      console.log(`[Telemetry] starting REST fallback (~${intervalMs}ms @ ${hz} Hz)`);

      _restInterval = setInterval(async () => {
        try {
          const r = await fetch("/webrtc/last-telemetry");
          const data = await r.json();
          if (data && data.platform) {
            applyTelemetry(data);
          }
        } catch (_) {}
      }, intervalMs);
    };

    window.stopRestTelemetry = function stopRestTelemetry() {
      if (_restInterval) {
        clearInterval(_restInterval);
        _restInterval = null;
        console.log("[Telemetry] stopped REST fallback");
      }
    };

    // Auto-start REST fallback
    window.startRestTelemetry(config.telemetryHz);

    window.cesiumViewer = viewer;

    console.log("[Cesium] Ready. Run sender_test.py then window.connectTelemetry('...') for WebRTC.");
  })
  .catch(console.error);