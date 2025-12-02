// gamepad.js
import { updateControllerHUD } from "./controllerHud.js";

let gpIndex = null;
let statusCallback = null;
let lastButtons = [];
let lastAxes = [];

// external: renderer.js calls this to hook HUD text
export function setGamepadStatusCallback(fn) {
    statusCallback = fn;
}

function emitStatus(msg, gp) {
    if (statusCallback) statusCallback(msg, gp);
    if (window.electronAPI?.log) {
        try {
            window.electronAPI.log("[gamepad]", msg);
        } catch (e) {
            console.error("[gamepad] log failed:", e);
        }
    } else {
        console.log("[gamepad]", msg);
    }
}

// connection events
window.addEventListener("gamepadconnected", (e) => {
    gpIndex = e.gamepad.index;
    emitStatus(`Connected: ${e.gamepad.id}`, e.gamepad);
});

window.addEventListener("gamepaddisconnected", (e) => {
    if (gpIndex === e.gamepad.index) {
        emitStatus(`Disconnected: ${e.gamepad.id}`, null);
        gpIndex = null;
        lastButtons = [];
        lastAxes = [];
    }
});

// main polling loop
export function pollGamepad() {
    if (gpIndex !== null) {
        const gp = navigator.getGamepads()[gpIndex];
        if (gp) {
            // Update controller HUD drawing
            updateControllerHUD(gp);

            // Button change logging
            gp.buttons.forEach((b, i) => {
                const pressed = b.pressed;
                if (lastButtons[i] !== pressed) {
                    lastButtons[i] = pressed;
                    emitStatus(`Button ${i}: ${pressed ? "pressed" : "released"}`, gp);
                }
            });

            // Axis change logging (with deadzone)
            gp.axes.forEach((v, i) => {
                const val = Math.round(v * 100) / 100;
                if (Math.abs(val) < 0.1) {
                    if (lastAxes[i] !== 0) {
                        lastAxes[i] = 0;
                        emitStatus(`Axis ${i}: 0`, gp);
                    }
                    return;
                }
                if (lastAxes[i] !== val) {
                    lastAxes[i] = val;
                    emitStatus(`Axis ${i}: ${val}`, gp);
                }
            });
        }
    }

    requestAnimationFrame(pollGamepad);
}
