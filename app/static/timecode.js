(() => {
  "use strict";

  const clock = document.getElementById("clock");
  const panel = document.getElementById("auth-panel");
  const tokenInput = document.getElementById("viewer-token");
  const connectButton = document.getElementById("connect-button");
  const showId = decodeURIComponent(location.pathname.split("/").filter(Boolean).pop() || "");

  let socket = null;
  let fpsText = "25";
  let fpsValue = 25;
  let dropFrame = false;
  let state = "IDLE";
  let anchorFrame = 0;
  let anchorServerUnixMs = 0;
  let serverOffsetMs = 0;
  let running = false;
  let reconnectTimer = null;
  let token = sessionStorage.getItem("pyrotimecode_view_token") || "";

  tokenInput.value = token;

  function nominalFps(value) {
    if (value === "29.97") return 30;
    if (value === "23.976") return 24;
    return Number.parseInt(value, 10);
  }

  function frameToTimecode(totalFrames, fpsString, isDropFrame) {
    let frames = Math.max(0, Math.floor(totalFrames));
    const nominal = nominalFps(fpsString);

    if (isDropFrame && fpsString === "29.97") {
      const dropFrames = 2;
      const framesPer10Minutes = 17982;
      const framesPerMinute = 1798;
      const tenMinuteChunks = Math.floor(frames / framesPer10Minutes);
      const remainder = frames % framesPer10Minutes;
      const extraMinutes = Math.max(0, Math.floor((remainder - dropFrames) / framesPerMinute));
      frames += dropFrames * 9 * tenMinuteChunks + dropFrames * extraMinutes;
    }

    const ff = frames % nominal;
    const totalSeconds = Math.floor(frames / nominal);
    const ss = totalSeconds % 60;
    const totalMinutes = Math.floor(totalSeconds / 60);
    const mm = totalMinutes % 60;
    const hh = Math.floor(totalMinutes / 60) % 100;
    const separator = isDropFrame ? ";" : ":";
    return [hh, mm, ss].map(v => String(v).padStart(2, "0")).join(":")
      + separator + String(ff).padStart(2, "0");
  }

  function estimatedServerNow() {
    return Date.now() + serverOffsetMs;
  }

  function currentFrame() {
    if (!running || anchorServerUnixMs <= 0) return anchorFrame;
    const elapsed = Math.max(0, estimatedServerNow() - anchorServerUnixMs);
    return anchorFrame + Math.floor(elapsed * fpsValue / 1000);
  }

  function updateAppearance() {
    clock.className = "";
    if (["PAUSED", "STOPPED", "FINISHED", "IDLE", "PREPARED", "ARMED"].includes(state)) {
      clock.classList.add("paused");
    }
    if (state === "HOLDOVER") clock.classList.add("holdover");
    if (state === "ERROR") clock.classList.add("error");
  }

  function render() {
    clock.textContent = frameToTimecode(currentFrame(), fpsText, dropFrame);
    requestAnimationFrame(render);
  }

  function applyAnchor(message) {
    fpsText = String(message.fps || fpsText);
    fpsValue = Number.parseFloat(fpsText);
    dropFrame = Boolean(message.drop_frame);
    anchorFrame = Number(message.absolute_frame || 0);
    anchorServerUnixMs = Number(message.source_unix_ms || Date.now());
    running = Boolean(message.running);
    state = String(message.state || state);
    updateAppearance();
  }

  function applySchedule(message) {
    fpsText = String(message.fps || fpsText);
    fpsValue = Number.parseFloat(fpsText);
    dropFrame = Boolean(message.drop_frame);
    const musicOffset = Number(message.music_offset_frames || 0);
    const prerollFrames = Number(message.preroll_frames || 0);
    anchorFrame = Math.max(0, musicOffset - prerollFrames);
    anchorServerUnixMs = Number(message.music_t0_unix_ms) - Math.round(prerollFrames * 1000 / fpsValue);
    running = true;
    state = "PREROLL";
    updateAppearance();
  }

  function handleSnapshot(message) {
    state = String(message.state || "IDLE");
    const config = message.config;
    if (config) {
      fpsText = String(config.fps || fpsText);
      fpsValue = Number.parseFloat(fpsText);
      dropFrame = Boolean(config.drop_frame);
    }
    if (message.last_anchor) applyAnchor(message.last_anchor);
    updateAppearance();
  }

  function sendClockPing() {
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    const requestId = crypto.randomUUID ? crypto.randomUUID() : String(Math.random());
    socket.send(JSON.stringify({
      type: "clock_ping",
      request_id: requestId,
      client_unix_ms: Date.now()
    }));
  }

  function handlePong(message) {
    const received = Date.now();
    const sent = Number(message.client_unix_ms);
    const server = (Number(message.server_receive_unix_ms) + Number(message.server_send_unix_ms)) / 2;
    const midpoint = (sent + received) / 2;
    const sample = server - midpoint;
    serverOffsetMs = serverOffsetMs === 0 ? sample : serverOffsetMs * 0.8 + sample * 0.2;
  }

  function connect() {
    token = tokenInput.value.trim();
    if (!token || !showId) return;
    sessionStorage.setItem("pyrotimecode_view_token", token);
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    socket = new WebSocket(`${protocol}//${location.host}/ws/view/${encodeURIComponent(showId)}`);

    socket.addEventListener("open", () => {
      socket.send(JSON.stringify({
        type: "auth",
        token,
        device_id: `WEB-${Math.random().toString(36).slice(2, 10)}`,
        protocol_version: 1
      }));
    });

    socket.addEventListener("message", event => {
      const message = JSON.parse(event.data);
      switch (message.type) {
        case "auth_ok":
          panel.classList.add("hidden");
          sendClockPing();
          setInterval(sendClockPing, 2000);
          break;
        case "snapshot": handleSnapshot(message); break;
        case "run_schedule": applySchedule(message); break;
        case "clock_anchor": applyAnchor(message); break;
        case "clock_pong": handlePong(message); break;
        case "pause":
          anchorFrame = Number(message.absolute_frame || anchorFrame);
          anchorServerUnixMs = Number(message.effective_at_unix_ms || estimatedServerNow());
          running = false;
          state = "PAUSED";
          updateAppearance();
          break;
        case "resume":
          anchorFrame = Number(message.absolute_frame || anchorFrame);
          anchorServerUnixMs = Number(message.effective_at_unix_ms || estimatedServerNow());
          running = true;
          state = "RUNNING";
          updateAppearance();
          break;
        case "stop":
          anchorFrame = Number(message.absolute_frame || anchorFrame);
          running = false;
          state = "STOPPED";
          updateAppearance();
          break;
        case "finished":
          anchorFrame = Number(message.final_frame || anchorFrame);
          running = false;
          state = "FINISHED";
          updateAppearance();
          break;
        case "error":
          state = "ERROR";
          updateAppearance();
          break;
      }
    });

    socket.addEventListener("close", () => {
      panel.classList.remove("hidden");
      clock.className = "error";
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connect, 2000);
    });
  }

  connectButton.addEventListener("click", connect);
  tokenInput.addEventListener("keydown", event => {
    if (event.key === "Enter") connect();
  });
  document.addEventListener("dblclick", () => document.documentElement.requestFullscreen?.());

  render();
  if (token) connect();
})();
