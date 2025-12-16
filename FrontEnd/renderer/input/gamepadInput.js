import { updateControllerHUD, BUTTONS } from "../ui/controllerHud.js";
import { axisToDrive } from "../utils/math.js";

export function startGamepadInput({
                                      log,
                                      model,
                                      onNextGear,
                                      onPrevGear,
                                      onLimitDown,
                                      onLimitUp,
                                      onTriggers,
                                      onStick,
                                  }) {
    let gpIndex = null;

    // edge tracking
    let lastDpadRight = false;
    let lastDpadLeft = false;
    let lastLB = false;
    let lastRB = false;

    function pressed(gp, idx) {
        return !!gp?.buttons?.[idx]?.pressed;
    }

    window.addEventListener("gamepadconnected", (e) => {
        gpIndex = e.gamepad.index;
        log?.(`Gamepad connected: ${e.gamepad.id}`);
    });

    window.addEventListener("gamepaddisconnected", (e) => {
        if (gpIndex === e.gamepad.index) {
            log?.(`Gamepad disconnected: ${e.gamepad.id}`);
            gpIndex = null;
            lastDpadRight = lastDpadLeft = lastLB = lastRB = false;
            onStick?.(0, 0);
            onTriggers?.(false, false);
        }
    });

    function loop() {
        const pads = (navigator.getGamepads && navigator.getGamepads()) || [];

        // auto acquire if needed (Windows)
        if (gpIndex === null) {
            const first = pads.findIndex(p => p && p.connected);
            if (first !== -1) {
                gpIndex = first;
                log?.(`Gamepad auto-selected: ${pads[gpIndex].id}`);
            }
        }

        const gp = gpIndex !== null ? pads[gpIndex] : null;

        if (gp && gp.connected) {
            // draw controller HUD (unchanged behavior)
            try { updateControllerHUD(gp); } catch {}

            // sticks: axis1 (L vertical), axis3 (R vertical)
            const left = axisToDrive(gp.axes?.[1] ?? 0);
            const right = axisToDrive(gp.axes?.[3] ?? 0);
            onStick?.(left, right);

            // triggers -> buoyancy rule
            const lt = pressed(gp, BUTTONS.LT);
            const rt = pressed(gp, BUTTONS.RT);
            onTriggers?.(lt, rt);

            // dpad gear cycle (edge-triggered)
            const dpadLeft = pressed(gp, BUTTONS.DPAD_LEFT);
            const dpadRight = pressed(gp, BUTTONS.DPAD_RIGHT);

            if (dpadRight && !lastDpadRight) onNextGear?.();
            if (dpadLeft && !lastDpadLeft) onPrevGear?.();

            lastDpadRight = dpadRight;
            lastDpadLeft = dpadLeft;

            // LB/RB limit adjust (edge-triggered)
            const lb = pressed(gp, BUTTONS.LB);
            const rb = pressed(gp, BUTTONS.RB);

            if (lb && !lastLB) onLimitDown?.();
            if (rb && !lastRB) onLimitUp?.();

            lastLB = lb;
            lastRB = rb;
        }

        requestAnimationFrame(loop);
    }

    requestAnimationFrame(loop);
}
