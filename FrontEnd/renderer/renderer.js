// renderer.js (ES module)

import { pollGamepad, setGamepadStatusCallback } from "./gamepad.js";
import { drawAttitudeHUD, setAttitude } from "./attitudeHud.js";

// =============================
// VERY FIRST: prove this file runs
// =============================
(function immediate() {
    if (window.electronAPI?.log) {
        window.electronAPI.log("renderer.js loaded (top-level)");
    } else {
        console.log("[renderer-local] renderer.js loaded, but electronAPI.log not available yet");
    }
})();

// Expose a test function so you can change pitch/roll from DevTools:
//   setMockHorizon(10, -20)
window.setMockHorizon = function (pitchDeg, rollDeg) {
    setAttitude(pitchDeg, rollDeg);
};

// =============================
// CONFIG
// =============================
//const SIGNALING_URL = "http://172.20.10.10:5000/offer";
const SIGNALING_URL = "http://192.168.50.108:8080/offer";
// =============================
// LOGGING
// =============================
function log(...args) {
    if (window.electronAPI?.log) {
        try {
            window.electronAPI.log(...args);
        } catch (e) {
            console.error("[renderer-local] error sending log via electronAPI.log:", e);
        }
    } else {
        console.log("[renderer-local]", ...args);
    }

    const statusLogEl = document.getElementById("status-log");
    if (statusLogEl) {
        statusLogEl.textContent = args.map(a => String(a)).join(" ");
    }
}

function setStatus(text) {
    const el = document.getElementById("status");
    if (el) el.textContent = text;
}

function clearVideoToBlack() {
    const video = document.getElementById("video");
    if (video) {
        video.srcObject = null;
    }
}

// =============================
// MAIN HUD (attitude + crosshair + label)
// =============================
function drawHUD() {
    const canvas = document.getElementById("hud");
    if (!canvas) {
        requestAnimationFrame(drawHUD);
        return;
    }

    const ctx = canvas.getContext("2d");

    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    // --- Attitude indicator ---
    drawAttitudeHUD(ctx, canvas.width, canvas.height);

    // --- Optional crosshair in the center ---
    const cx = canvas.width / 2;
    const cy = canvas.height / 2;

    ctx.strokeStyle = "lime";
    ctx.lineWidth = 1;

    ctx.beginPath();
    ctx.moveTo(cx - 15, cy);
    ctx.lineTo(cx + 15, cy);
    ctx.moveTo(cx, cy - 15);
    ctx.lineTo(cx, cy + 15);
    ctx.stroke();

    // HUD label
    ctx.font = "14px monospace";
    ctx.fillStyle = "lime";
    ctx.fillText("HUD ONLINE", 20, 30);

    requestAnimationFrame(drawHUD);
}

// =============================
// WEBRTC + RECONNECT
// =============================
let pc = null;
let reconnectTimer = null;
let isConnecting = false;

function scheduleReconnect(reason) {
    log("Scheduling reconnect in 7s. Reason:", reason);
    setStatus(`Camera disconnected (${reason || "unknown"}). Reconnecting in 7s...`);

    if (pc) {
        try {
            log("Closing PeerConnection");
            pc.close();
        } catch (e) {
            console.error("Error closing peer connection:", e);
        }
        pc = null;
    }

    clearVideoToBlack();
    isConnecting = false;

    if (reconnectTimer) {
        clearTimeout(reconnectTimer);
    }

    reconnectTimer = setTimeout(startWebRTC, 7000);
}

async function startWebRTC() {
    if (isConnecting) {
        log("startWebRTC(): already connecting, aborting");
        return;
    }
    isConnecting = true;

    if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
    }

    log("Starting WebRTC connection to", SIGNALING_URL);
    setStatus("Connecting to camera...");
    clearVideoToBlack();

    try {
        if (typeof RTCPeerConnection === "undefined") {
            throw new Error("RTCPeerConnection is not available in this environment");
        }

        pc = new RTCPeerConnection();

        pc.ontrack = (event) => {
            log("ontrack fired, attaching stream");
            const video = document.getElementById("video");
            if (!video) {
                log("video element not found");
                return;
            }
            video.srcObject = event.streams[0];

            video
                .play()
                .then(() => {
                    log("Video playing");
                    setStatus("Camera stream active");
                })
                .catch((e) => {
                    console.error("video play failed:", e);
                    setStatus("Camera stream active (play failed)");
                });
        };

        pc.onconnectionstatechange = () => {
            const state = pc.connectionState;
            log("PeerConnection state:", state);
            if (state === "failed" || state === "disconnected" || state === "closed") {
                scheduleReconnect(state);
            }
        };

        log("Adding recvonly video transceiver");
        pc.addTransceiver("video", { direction: "recvonly" });

        log("Creating offer");
        const offer = await pc.createOffer();
        log("Setting local description");
        await pc.setLocalDescription(offer);

        log("Sending offer via fetch to", SIGNALING_URL);
        const res = await fetch(SIGNALING_URL, {
            method: "POST",
            body: JSON.stringify(pc.localDescription),
            headers: { "Content-Type": "application/json" }
        });

        log("Fetch returned, status:", res.status, res.statusText);

        if (!res.ok) {
            throw new Error(`HTTP error from Pi: ${res.status} ${res.statusText}`);
        }

        const answer = await res.json();
        log("Answer received type:", answer && answer.type);

        if (!answer || !answer.type || !answer.sdp) {
            throw new Error("Invalid WebRTC answer from Pi (missing type or sdp)");
        }

        log("Setting remote description");
        await pc.setRemoteDescription(answer);

        setStatus("Camera connected, waiting for video...");
        isConnecting = false;
        log("startWebRTC() completed successfully");
    } catch (err) {
        console.error("startWebRTC() failed:", err);
        scheduleReconnect(err?.message || String(err));
    }
}

// =============================
// INIT
// =============================
window.addEventListener("DOMContentLoaded", () => {
    log("DOMContentLoaded – initializing HUD, gamepad, and camera");
    setStatus("UI ready, starting camera...");

    // Start HUD (attitude indicator + crosshair) – runs even if no video
    requestAnimationFrame(drawHUD);

    // Gamepad text output into #gamepad-msg
    setGamepadStatusCallback((msg) => {
        const el = document.getElementById("gamepad-msg");
        if (el) el.textContent = msg;
    });

    // Start gamepad polling & controller HUD (handled in gamepad.js + controllerHud.js)
    pollGamepad();

    // Start WebRTC video
    startWebRTC();

    // Optional: initial “level” attitude
    setAttitude(0, 0);
});

window.addEventListener("resize", () => {
    const canvas = document.getElementById("hud");
    if (canvas) {
        canvas.width = window.innerWidth;
        canvas.height = window.innerHeight;
    }
});
