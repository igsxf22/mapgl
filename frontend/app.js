// frontend/app.js
fetch("/api/config")
  .then(r => r.json())
  .then(async (config) => {
    console.log("[Cesium] Config loaded", config);

    const ionToken = (config.cesiumIonToken || "").trim();
    if (ionToken) {
      Cesium.Ion.defaultAccessToken = ionToken;
    }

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
      requestRenderMode: false,
      terrain: ionToken ? Cesium.Terrain.fromWorldTerrain() : undefined,
    });

    // Basemap
    viewer.imageryLayers.removeAll();
    const basemap = (config.basemap || "street").toLowerCase();

    if (basemap === "satellite" && ionToken) {
      try {
        const imageryProvider = await Cesium.IonImageryProvider.fromAssetId(2);
        viewer.imageryLayers.addImageryProvider(imageryProvider);
      } catch (e) {
        console.error("[Basemap] Failed to load Ion imagery:", e);
      }
    } else {
      viewer.imageryLayers.addImageryProvider(
        new Cesium.UrlTemplateImageryProvider({
          url: "https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"
        })
      );
    }

    // Buildings
    if (ionToken) {
      try {
        const osmBuildings = await Cesium.createOsmBuildingsAsync();
        osmBuildings.maximumScreenSpaceError = config.buildingSSE ?? 24;
        osmBuildings.dynamicScreenSpaceError = config.buildingDynamicError ?? true;
        viewer.scene.primitives.add(osmBuildings);
      } catch (e) {
        console.error("[Cesium] Failed to load OSM Buildings:", e);
      }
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
      viewer.scene.requestRender();
    }

    function waitForIceGatheringComplete(peerConnection) {
      if (peerConnection.iceGatheringState === "complete") {
        return Promise.resolve();
      }

      return new Promise((resolve) => {
        const onStateChange = () => {
          if (peerConnection.iceGatheringState === "complete") {
            peerConnection.removeEventListener("icegatheringstatechange", onStateChange);
            resolve();
          }
        };

        peerConnection.addEventListener("icegatheringstatechange", onStateChange);
      });
    }

    window.applyTelemetry = applyTelemetry;

    let webrtcPC = null;
    let outboundStreamPC = null;
    let outboundCanvasStream = null;
    let outboundStreamSessionId = null;
    let pendingOutboundIceCandidates = [];
    let streamHealthInterval = null;

    function stopStreamHealthMonitor() {
      if (streamHealthInterval) {
        clearInterval(streamHealthInterval);
        streamHealthInterval = null;
      }
    }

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
        if (channel.label === "telemetry") {
          channel.onmessage = (ev) => {
            try { applyTelemetry(JSON.parse(ev.data)); } catch (_) {}
          };
          channel.onopen = () => window.stopRestTelemetry && window.stopRestTelemetry();
        }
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

    window.stopRenderedStream = function stopRenderedStream() {
      stopStreamHealthMonitor();
      outboundStreamSessionId = null;
      pendingOutboundIceCandidates = [];

      if (outboundCanvasStream) {
        outboundCanvasStream.getTracks().forEach((track) => track.stop());
        outboundCanvasStream = null;
      }

      if (outboundStreamPC) {
        outboundStreamPC.close();
        outboundStreamPC = null;
      }
    };

    window.publishRenderedStream = async function publishRenderedStream(targetHz) {
      console.log("[publishRenderedStream] Started, outboundStreamPC:", outboundStreamPC);
      if (outboundStreamPC) {
        console.warn("[publishRenderedStream] Stream already active");
        return;
      }

      const hz = Math.max(1, Number(targetHz) || config.telemetryHz || 20);
      const canvas = viewer.scene.canvas;
      outboundCanvasStream = canvas.captureStream(hz);

      const videoTrack = outboundCanvasStream.getVideoTracks()[0];
      if (!videoTrack) {
        outboundCanvasStream = null;
        throw new Error("Canvas capture did not produce a video track.");
      }

      outboundStreamPC = new RTCPeerConnection({
        iceServers: [{ urls: "stun:stun.l.google.com:19302" }]
      });

      outboundStreamPC.onicecandidate = (event) => {
        if (!event.candidate) {
          return;
        }

        const payload = event.candidate.toJSON();
        if (!outboundStreamSessionId) {
          pendingOutboundIceCandidates.push(payload);
          return;
        }

        fetch(`/stream/browser/ice/${outboundStreamSessionId}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ candidates: [payload] }),
        }).catch((error) => {
          console.warn("[Stream] ICE candidate post failed", error);
        });
      };

      outboundStreamPC.onconnectionstatechange = () => {
        if (["failed", "closed", "disconnected"].includes(outboundStreamPC.connectionState)) {
          window.stopRenderedStream();
        }
      };

      outboundStreamPC.addTrack(videoTrack, outboundCanvasStream);

      const offer = await outboundStreamPC.createOffer();
      await outboundStreamPC.setLocalDescription(offer);
      await waitForIceGatheringComplete(outboundStreamPC);

      const response = await fetch("/stream/browser/offer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sdp: outboundStreamPC.localDescription.sdp }),
      });

      if (!response.ok) {
        window.stopRenderedStream();
        throw new Error(`Stream offer failed: ${response.status}`);
      }

      const answer = await response.json();
      outboundStreamSessionId = answer.session_id;

      if (pendingOutboundIceCandidates.length > 0) {
        await fetch(`/stream/browser/ice/${outboundStreamSessionId}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ candidates: pendingOutboundIceCandidates }),
        });
        pendingOutboundIceCandidates = [];
      }

      await outboundStreamPC.setRemoteDescription({
        type: answer.type,
        sdp: answer.sdp,
      });

      console.log(`[Stream] Publishing rendered video at ${hz} Hz via session ${answer.session_id}`);
      return answer.session_id;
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

    // Stream UI Controls
    const startBtn = document.getElementById("stream-start-btn");
    const stopBtn = document.getElementById("stream-stop-btn");
    const statusDiv = document.getElementById("stream-status");

    function updateStreamStatus(isActive, message) {
      statusDiv.classList.toggle("active", isActive);
      statusDiv.textContent = `Stream: ${message}`;
    }

    function startStreamHealthMonitor(sessionId) {
      stopStreamHealthMonitor();

      streamHealthInterval = setInterval(async () => {
        try {
          const resp = await fetch(`/stream/browser/${sessionId}`);
          if (!resp.ok) {
            throw new Error(`session ${resp.status}`);
          }

          const snapshot = await resp.json();
          if (["failed", "closed", "disconnected"].includes(snapshot.connection_state)) {
            throw new Error(`session ${snapshot.connection_state}`);
          }
        } catch (err) {
          console.warn("[Stream] Session health check failed", err);
          window.stopRenderedStream();
          updateStreamStatus(false, "offline (session lost)");
          startBtn.disabled = false;
          stopBtn.disabled = true;
        }
      }, 3000);
    }

    startBtn.addEventListener("click", async () => {
      startBtn.disabled = true;
      stopBtn.disabled = false;
      updateStreamStatus(true, "starting...");

      try {
        const sessionId = await window.publishRenderedStream(config.telemetryHz);
        updateStreamStatus(true, `active (${sessionId})`);
        startStreamHealthMonitor(sessionId);
      } catch (err) {
        console.error("[Stream] Failed to start:", err);
        updateStreamStatus(false, `error: ${err.message}`);
        startBtn.disabled = false;
        stopBtn.disabled = true;
      }
    });

    stopBtn.addEventListener("click", () => {
      window.stopRenderedStream();
      updateStreamStatus(false, "offline");
      startBtn.disabled = false;
      stopBtn.disabled = true;
    });

    // Auto-start stream on load
    console.log("[Stream] Setting up auto-start");
    startBtn.disabled = true;
    stopBtn.disabled = false;
    updateStreamStatus(true, "starting...");

    window.publishRenderedStream(config.telemetryHz)
      .then(sessionId => {
        console.log("[Stream] Auto-started with session:", sessionId);
        updateStreamStatus(true, `active (${sessionId})`);
        startStreamHealthMonitor(sessionId);
      })
      .catch(err => {
        console.error("[Stream] Failed to auto-start:", err);
        updateStreamStatus(false, `error: ${err.message}`);
        startBtn.disabled = false;
        stopBtn.disabled = true;
      });

    window.cesiumViewer = viewer;
    console.log("[Cesium] Ready.");
  })
  .catch(console.error);