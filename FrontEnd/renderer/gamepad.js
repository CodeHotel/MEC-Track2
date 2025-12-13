// gamepad.js
import { updateControllerHUD } from "./controllerHud.js";

let gpIndex = null;
let statusCallback = null;
let lastButtons = [];
let lastAxes = [];

// === MOTOR CONTROL CONFIG ===
// Set this to your Pi's IP/host (same machine you're hitting for /offer)
const PI_HOST = "172.20.10.10";
const CONTROL_URL = `http://${PI_HOST}:5000/control`;

let lastMotor1 = null;
let lastMotor2 = null;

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

/**
 * Convert raw axis (-1..1) to motor value (-1..1) with deadzone & rounding.
 * We invert Y so pushing the stick forward (up) is positive.
 */
function axisToMotor(value) {
    const deadzone = 0.1;

    let v = -value; // invert: up on stick -> positive motor
    if (Math.abs(v) < deadzone) v = 0;

    // clamp & round to 2 decimals
    v = Math.max(-1, Math.min(1, v));
    v = Math.round(v * 100) / 100;
    return v;
}

function sendMotorCommand(motor1, motor2) {
    // Avoid chatty network: only POST on change
    if (motor1 === lastMotor1 && motor2 === lastMotor2) return;

    lastMotor1 = motor1;
    lastMotor2 = motor2;

    const payload = {
        motorEnable: true,
        motor1,
        motor2
    };

    fetch(CONTROL_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
    }).catch(err => {
        emitStatus(`motor POST failed: ${err.message}`, null);
        console.error("[gamepad] motor POST error:", err);
    });
}

function stopMotors() {
    sendMotorCommand(0, 0);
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

        // Ensure motors stop when controller drops
        stopMotors();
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

            // Motor outputs from sticks:
            // L-vert (axis 1) -> motor1
            // R-vert (axis 3) -> motor2
            const motor1 = axisToMotor(gp.axes[1]); // left stick vertical
            const motor2 = axisToMotor(gp.axes[3]); // right stick vertical
            sendMotorCommand(motor1, motor2);
        }
    }

    requestAnimationFrame(pollGamepad);
}
