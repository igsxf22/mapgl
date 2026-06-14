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

    /**
     * Smooth animated update (kept for manual / user-initiated moves).
     * Uses flyTo with duration for a cinematic feel.
     */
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
        duration: 1.4,
      });
    }

    /**
     * Fast / immediate camera update for live telemetry.
     * Just applies every telemetry packet that arrives (from REST polling or DataChannel).
     * The poll rate (or sender rate) is controlled directly by TELEMETRY_HZ.
     */
    function applyLiveView(platform, cam) {
      const abs = composeAbsoluteView(platform, cam);
      if (!abs) return;

      viewer.camera.setView({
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
      });
    }

    // Initial (smooth) load using the config values
    applyView(currentPlatform, currentCamera);

    // NOTE: Legacy polling to /api/platform + /api/camera has been removed.
    // We are now WebRTC-only for real-time control (DataChannel or the /webrtc/telemetry fallback).

    // Expose helpers for console / external control
    window.cesiumViewer = viewer;
    window.composeAbsoluteView = composeAbsoluteView;
    window.applyView = applyView;
    window.applyLiveView = applyLiveView;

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
    console.log("Real-time updates now come exclusively via WebRTC (DataChannel preferred) or the /webrtc/telemetry fallback.");
    console.log("Legacy direct PATCH to /api/platform + /api/camera is no longer used for live control.");

    // ============================================
    // PHASE 1: WebRTC Telemetry Receiver
    // Expects data in the new TelemetryMessage shape:
    // { platform: {lat,lon,alt,roll,pitch,yaw}, mount1:{roll,pitch,yaw}, camera:{fov,mode}, aux:... }
    // ============================================

    let teleDataChannel = null;
    let webrtcPC = null;

    /**
     * Simple adapter: turn TelemetryMessage into the legacy {platform, camera} shape
     * that the existing applyView / composeAbsoluteView expect.
     */
    function telemetryToLegacy(tele) {
      const p = tele && tele.platform ? tele.platform : {};
      const m1 = tele && tele.mount1 ? tele.mount1 : {};

      const legacyPlatform = {
        latitude: p.lat,
        longitude: p.lon,
        height: p.alt,
        roll: p.roll,
        pitch: p.pitch,
        heading: p.yaw,
      };

      const legacyCam = {
        roll: m1.roll || 0,
        pitch: m1.pitch || -30,
        heading: m1.yaw || 0,
        // fov etc. could be used later for camera control
      };

      return { platform: legacyPlatform, camera: legacyCam };
    }

    // Counter so user can see telemetry is actually arriving
    let _telemetryCount = 0;

    function applyTelemetry(telemetryMsg) {
      try {
        const mapped = telemetryToLegacy(telemetryMsg);
        currentPlatform = mapped.platform;
        currentCamera = mapped.camera;

        applyLiveView(mapped.platform, mapped.camera);

        _telemetryCount++;
        if (_telemetryCount % 20 === 0) {
          console.log(`[Telemetry] received + applied packet #${_telemetryCount}`, telemetryMsg.platform);
        }
      } catch (e) {
        console.warn("[Telemetry] could not apply message", e);
      }
    }

    /**
     * Connect as a WebRTC answerer for a given session id (from the Python sender).
     * Usage from console:
     *    window.connectTelemetry("abcdef123456")
     */
    window.connectTelemetry = async function connectTelemetry(sessionId) {
      if (!sessionId) {
        console.error("Usage: window.connectTelemetry('<session_id>')  -- from python sender output");
        return;
      }

      console.log("[WebRTC] connecting as answerer for session", sessionId);

      webrtcPC = new RTCPeerConnection({
        iceServers: [{ urls: "stun:stun.l.google.com:19302" }]
      });

      // Send our ICE candidates to the signaling server as they are discovered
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
        teleDataChannel = channel;
        console.log("[WebRTC] received DataChannel:", channel.label);

        channel.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            applyTelemetry(msg);   // this now prints every ~20 packets
          } catch (err) {
            console.warn("[WebRTC] bad telemetry packet", err);
          }
        };

        channel.onopen = () => {
          console.log("%c[WebRTC] telemetry DataChannel OPEN — you should now see movement + logs", "color:#0a0");
          // Stop the REST fallback now that the low-latency path is live.
          // (Prevents duplicate applies and extra HTTP traffic.)
          if (window.stopRestTelemetry) window.stopRestTelemetry();
        };
      };

      // Fetch current offer from signaling server
      const sessResp = await fetch(`/webrtc/session/${sessionId}`);
      const sess = await sessResp.json();

      if (!sess.offer) {
        console.error("[WebRTC] no offer found for that session yet. Make sure the python sender is running.");
        return;
      }

      // Set remote description (offer from python)
      await webrtcPC.setRemoteDescription({ type: "offer", sdp: sess.offer });

      // Create our answer
      const answer = await webrtcPC.createAnswer();
      await webrtcPC.setLocalDescription(answer);

      // Post the answer back
      await fetch(`/webrtc/answer/${sessionId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sdp: answer.sdp }),
      });

      console.log("[WebRTC] answer posted for session", sessionId);
      console.log("[WebRTC] waiting for DataChannel to open and for ICE to complete...");
    };

    // Convenience: apply a manual/full telemetry object (useful while testing without full WebRTC)
    window.applyTelemetry = applyTelemetry;

    // Fast REST fallback for external telemetry senders (high rate, no WebRTC required).
    // This is now started automatically for a smoother "just run the test sender" experience.
    let _restTelemetryInterval = null;

    window.startRestTelemetry = function startRestTelemetry(targetHz) {
      if (_restTelemetryInterval) return; // already running
      const hz = Number.isFinite(targetHz) ? targetHz : (config.telemetryHz || 20);
      const intervalMs = Math.max(20, Math.round(1000 / hz));
      console.log(`[Telemetry] starting fast REST fallback (~${intervalMs}ms @ ${hz} Hz) from /webrtc/last-telemetry`);
      _restTelemetryInterval = setInterval(async () => {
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
      if (_restTelemetryInterval) {
        clearInterval(_restTelemetryInterval);
        _restTelemetryInterval = null;
        console.log("[Telemetry] stopped fast REST fallback");
      }
    };

    // Auto-start using the rate from the server (TELEMETRY_HZ in .env).
    // For true lowest-latency 20 fps, run the connectTelemetry() command printed by the sender.
    const configuredHz = config.telemetryHz || 20;
    window.startRestTelemetry(configuredHz);

    console.log("=== WebRTC-only Telemetry + Platform+Camera ===");
    console.log("• Run sender_test.py, then paste the printed connectTelemetry('...') line into this console.");
    console.log("• That opens a true WebRTC DataChannel for ~20 fps smooth orbiting.");
    console.log("• The page also auto-starts a REST fallback (polls /webrtc/last-telemetry) so motion works even");
    console.log("  before you click connect (lower latency once DataChannel is up).");
    console.log("• No more legacy /api/platform + /api/camera polling.");
    console.log("Helpers: window.applyLiveView(p, c) | window.applyView(p, c) (smooth fly) | window.applyTelemetry(msg)");
  })
  .catch(console.error);
