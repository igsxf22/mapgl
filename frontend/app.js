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
     * Fast / immediate camera update for live telemetry or polling from external scripts.
     * Uses setView (no animation) so the view tracks a moving platform in real time.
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

    // Initial (smooth) load
    applyView(currentPlatform, currentCamera);

    // === Live polling for external scripts (now uses immediate updates for real-time feel) ===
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

        // Use fast immediate update so external scripts (like sender_test.py)
        // produce smooth orbiting instead of slow flyTo animations.
        applyLiveView(latestPlatform, latestCamera);
      } catch (e) {
        // silent (network blips are fine)
      }
    }

    function startPolling() {
      // Faster interval is now fine because we use setView instead of expensive flyTo
      setInterval(pollState, 250);
    }
    startPolling();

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
    console.log("Initial state can come from /api/state, /api/config, or separate platform+camera.");
    console.log("Live control: PATCH /api/platform + /api/camera  (recommended)");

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

        // Use live/immediate update for high-rate WebRTC telemetry.
        // flyTo (used by the old polling path) is too slow for 10-20Hz live tracking.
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

    window.startRestTelemetry = function startRestTelemetry() {
      if (_restTelemetryInterval) return; // already running
      console.log("[Telemetry] starting fast REST fallback (~120ms) from /webrtc/last-telemetry");
      _restTelemetryInterval = setInterval(async () => {
        try {
          const r = await fetch("/webrtc/last-telemetry");
          const data = await r.json();
          if (data && data.platform) {
            applyTelemetry(data);
          }
        } catch (_) {}
      }, 120);
    };

    window.stopRestTelemetry = function stopRestTelemetry() {
      if (_restTelemetryInterval) {
        clearInterval(_restTelemetryInterval);
        _restTelemetryInterval = null;
        console.log("[Telemetry] stopped fast REST fallback");
      }
    };

    // Auto-start the fast path by default. This makes external scripts (sender_test.py etc.)
    // produce smooth real-time camera motion without any manual console commands.
    // You can still use full WebRTC DataChannel with window.connectTelemetry() later if desired.
    // Call window.stopRestTelemetry() if you prefer the pure legacy polling or manual control.
    window.startRestTelemetry();

    console.log("=== Live Telemetry + Platform+Camera ready (smoother real-time updates) ===");
    console.log("• External scripts (e.g. sender_test.py) now produce smooth motion automatically");
    console.log("• Fast REST fallback is auto-started (~120ms updates)");
    console.log("• For full WebRTC DataChannel: window.connectTelemetry('the-session-id')");
    console.log("• Stop the auto-fast path if needed: window.stopRestTelemetry()");
    console.log("Helpers: window.applyLiveView(p, c) | window.applyView(p, c) (animated) | window.applyTelemetry(msg)");
  })
  .catch(console.error);
