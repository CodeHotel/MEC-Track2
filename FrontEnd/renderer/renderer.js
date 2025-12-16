import { CONTROL_PERIOD_MS, POLL_URL, OFFER_URL } from "./config.js";
import { makeLogger } from "./utils/log.js";

import { createControlModel, nextGear, prevGear, adjustActiveLimit, updateBuoyancyFromTriggers, buildPollPayload } from "./control/controlModel.js";
import { installPushToTalk } from "./input/keyboardInput.js";
import { startGamepadInput } from "./input/gamepadInput.js";

import { createPiApi } from "./net/piApi.js";
import { createWebRtcClient } from "./webrtc/webrtcClient.js";
import { startHudLoop } from "./ui/hud/hud.js";

const { log, setStatus } = makeLogger();

const controlModel = createControlModel();

// latest server snapshot (used by HUD)
let serverState = {};

// Pi API
const api = createPiApi({ pollUrl: POLL_URL, log });

// WebRTC
const webrtc = createWebRtcClient({ offerUrl: OFFER_URL, log, setStatus });

// Push-to-talk: SPACE
installPushToTalk({
    onChange: (speaking) => {
        controlModel.client_speaking = speaking;
    }
});

// Gamepad input rules
startGamepadInput({
    log,
    model: controlModel,
    onNextGear: () => nextGear(controlModel),
    onPrevGear: () => prevGear(controlModel),
    onLimitDown: () => adjustActiveLimit(controlModel, -0.1),
    onLimitUp: () => adjustActiveLimit(controlModel, +0.1),
    onTriggers: (lt, rt) => updateBuoyancyFromTriggers(controlModel, lt, rt),
    onStick: (left, right) => {
        controlModel.leftStick = left;
        controlModel.rightStick = right;
    }
});

// HUD loop reads serverState
startHudLoop({
    getState: () => serverState
});

// 50Hz control loop -> POST /poll
function startControlLoop() {
    setInterval(() => {
        const payload = buildPollPayload(controlModel);

        api.pollCoalesced(payload, (state) => {
            if (state) {
                serverState = state; // update HUD source of truth
            }
        });
    }, CONTROL_PERIOD_MS);
}

// Boot
window.addEventListener("DOMContentLoaded", () => {
    log("Renderer boot");
    setStatus("Starting A/V call + control...");

    // Start WebRTC immediately, but also “wake” on user gesture (helps autoplay/audio)
    webrtc.start();
    window.addEventListener("pointerdown", () => webrtc.start(), { once: true });
    window.addEventListener("keydown", () => webrtc.start(), { once: true });

    startControlLoop();
    setStatus("Running (control + A/V)");
});
