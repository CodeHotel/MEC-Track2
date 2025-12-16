import { clamp01, cycleIndex } from "../utils/math.js";

const GEARS = ["main", "aux", "submerge"];

export function createControlModel() {
    return {
        // state we send (desired)
        gear: "main",
        buoyancy: "still", // "rise" | "fall" | "still"
        client_speaking: false,

        motor_limit: 0.5,
        propeller_limit: 0.5,

        // stick drives (always updated from gamepad)
        leftStick: 0,
        rightStick: 0,

        // button latches for edge detection are handled in input modules
    };
}

export function nextGear(model) {
    const i = GEARS.indexOf(model.gear);
    model.gear = GEARS[cycleIndex(i + 1, GEARS.length)];
}
export function prevGear(model) {
    const i = GEARS.indexOf(model.gear);
    model.gear = GEARS[cycleIndex(i - 1, GEARS.length)];
}

export function adjustActiveLimit(model, delta) {
    // “active limit” depends on gear:
    // main/aux => motor_limit, submerge => propeller_limit
    if (model.gear === "submerge") {
        model.propeller_limit = clamp01(Math.round((model.propeller_limit + delta) * 10) / 10);
    } else {
        model.motor_limit = clamp01(Math.round((model.motor_limit + delta) * 10) / 10);
    }
}

// buoyancy rules:
// RT => rise, LT => fall, both or neither => still
export function updateBuoyancyFromTriggers(model, ltPressed, rtPressed) {
    if (rtPressed && !ltPressed) model.buoyancy = "rise";
    else if (ltPressed && !rtPressed) model.buoyancy = "fall";
    else model.buoyancy = "still";
}

/**
 * Build the strict /poll payload matching the Pi server contract.
 * - main/aux => sticks control motors; propellers forced to 0
 * - submerge => sticks control propellers; motors forced to 0
 */
export function buildPollPayload(model) {
    const left = model.leftStick ?? 0;
    const right = model.rightStick ?? 0;

    const payload = {
        gear: model.gear,
        buoyancy: model.buoyancy,
        client_speaking: !!model.client_speaking,

        motor_limit: model.motor_limit,
        propeller_limit: model.propeller_limit,

        left_motor_drive: 0,
        right_motor_drive: 0,
        left_propeller_drive: 0,
        right_propeller_drive: 0,
    };

    if (model.gear === "submerge") {
        payload.left_propeller_drive = left;
        payload.right_propeller_drive = right;
    } else {
        payload.left_motor_drive = left;
        payload.right_motor_drive = right;
    }

    return payload;
}
