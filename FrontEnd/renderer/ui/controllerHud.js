// controllerHud.js

export const BUTTONS = {
    A: 0, B: 1, X: 2, Y: 3,
    LB: 4, RB: 5,
    LT: 6, RT: 7,
    SELECT: 8, START: 9,
    DPAD_UP: 12, DPAD_DOWN: 13,
    DPAD_LEFT: 14, DPAD_RIGHT: 15,
    HOME: 16
};

export function updateControllerHUD(gp) {
    const canvas = document.getElementById("controller-hud");
    if (!canvas || !gp) return;

    const ctx = canvas.getContext("2d");

    // Sync canvas size to CSS to avoid stretching/clipping
    const rect = canvas.getBoundingClientRect();
    if (canvas.width !== rect.width || canvas.height !== rect.height) {
        canvas.width = rect.width;
        canvas.height = rect.height;
    }

    const W = canvas.width;
    const H = canvas.height;

    ctx.clearRect(0, 0, W, H);
    ctx.strokeStyle = "#0f0";
    ctx.fillStyle = "#0f0";
    ctx.lineWidth = 2;
    ctx.font = "9px monospace";

    const P = 10; // padding from edges

    // Sticks at far left/right
    const leftStickX  = P + 10;
    const rightStickX = W - P - 10;

    // DPAD / FACE centers between sticks
    const spanX = rightStickX - leftStickX;
    let dpadCenterX = leftStickX  + spanX * 0.30;
    let faceCenterX = leftStickX  + spanX * 0.70;

    const centerX = W / 2;

    // ---------- Vertical layout ----------

    const triggersY = P + 6;          // LT / RT row
    const bumpersY  = triggersY + 26; // LB / RB row
    const menuY     = bumpersY + 24;  // SEL / STR row
    const homeY     = menuY + 20;     // HOME row

    // Circle clusters (DPAD / FACE)
    const clusterY = H - 60;          // center of DPAD & FACE circles
    const labelY   = H - 15;          // text baseline for "DPAD"/"FACE"

    // STICKS: long, independent of other layout
    const sticksTopY    = P + 20;
    const sticksBottomY = H - P - 20;
    const sticksH       = Math.max(40, sticksBottomY - sticksTopY);

    // ---------- Ensure RB/RT aren't clipped ----------

    const trigWidth  = 56;
    const trigHeight = 13;

    // Make sure right cluster has room for full width
    const maxCenterRight = W - P - trigWidth / 2 - 2;
    const minCenterLeft  = P + trigWidth / 2 + 2;

    dpadCenterX  = Math.max(minCenterLeft, dpadCenterX);
    faceCenterX  = Math.min(maxCenterRight, faceCenterX);

    // ===============================
    // TRIGGERS (LT / RT)
    // ===============================
    drawRectButton(
        ctx,
        dpadCenterX - trigWidth / 2,
        triggersY,
        trigWidth,
        trigHeight,
        gp.buttons[BUTTONS.LT].pressed
    );
    ctx.fillText("LT", dpadCenterX - 6, triggersY - 2);

    drawRectButton(
        ctx,
        faceCenterX - trigWidth / 2,
        triggersY,
        trigWidth,
        trigHeight,
        gp.buttons[BUTTONS.RT].pressed
    );
    ctx.fillText("RT", faceCenterX - 6, triggersY - 2);

    // ===============================
    // BUMPERS (LB / RB) – same size as triggers
    // ===============================
    const bumpWidth  = trigWidth;
    const bumpHeight = trigHeight;

    drawRectButton(
        ctx,
        dpadCenterX - bumpWidth / 2,
        bumpersY,
        bumpWidth,
        bumpHeight,
        gp.buttons[BUTTONS.LB].pressed
    );
    ctx.fillText("LB", dpadCenterX - 6, bumpersY - 2);

    drawRectButton(
        ctx,
        faceCenterX - bumpWidth / 2,
        bumpersY,
        bumpWidth,
        bumpHeight,
        gp.buttons[BUTTONS.RB].pressed
    );
    ctx.fillText("RB", faceCenterX - 6, bumpersY - 2);

    // ===============================
    // MENU BUTTONS (Select / Start / Home)
    // ===============================
    drawRectButton(ctx, centerX - 42, menuY, 26, 11, gp.buttons[BUTTONS.SELECT].pressed);
    ctx.fillText("SEL", centerX - 40, menuY - 2);

    drawRectButton(ctx, centerX + 16, menuY, 26, 11, gp.buttons[BUTTONS.START].pressed);
    ctx.fillText("STR", centerX + 18, menuY - 2);

    drawRectButton(ctx, centerX - 13, homeY, 26, 13, gp.buttons[BUTTONS.HOME].pressed);
    ctx.fillText("HOME", centerX - 20, homeY + 22);

    // ===============================
    // STICKS – long vertical bars, independent
    // ===============================
    const leftY  = -gp.axes[1];   // up positive
    const rightY = -gp.axes[3];

    drawStickBar(ctx, leftStickX,  sticksTopY, sticksH, leftY);
    ctx.fillText("L-vert", leftStickX - 20, sticksTopY - 4);

    drawStickBar(ctx, rightStickX, sticksTopY, sticksH, rightY);
    ctx.fillText("R-vert", rightStickX - 24, sticksTopY - 4);

    // ===============================
    // DPAD – between sticks, left cluster
    // ===============================
    drawDpad(ctx, dpadCenterX, clusterY, gp);
    ctx.fillText("DPAD", dpadCenterX - 16, labelY);

    // ===============================
    // FACE BUTTONS – between sticks, right cluster
    // ===============================
    drawFaceButtons(ctx, faceCenterX, clusterY, gp);
    ctx.fillText("FACE", faceCenterX - 18, labelY);
}


// ---------------------------------
// Drawing helpers
// ---------------------------------

function drawCircleButton(ctx, x, y, r, pressed) {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.stroke();
    if (pressed) ctx.fill();
}

function drawRectButton(ctx, x, y, w, h, pressed) {
    ctx.beginPath();
    ctx.rect(x, y, w, h);
    ctx.stroke();
    if (pressed) ctx.fillRect(x, y, w, h);
}

function drawDpad(ctx, x, y, gp) {
    const r = 9;

    drawCircleButton(ctx, x,     y - 18, r, gp.buttons[BUTTONS.DPAD_UP].pressed);
    drawCircleButton(ctx, x,     y + 18, r, gp.buttons[BUTTONS.DPAD_DOWN].pressed);
    drawCircleButton(ctx, x - 18, y,     r, gp.buttons[BUTTONS.DPAD_LEFT].pressed);
    drawCircleButton(ctx, x + 18, y,     r, gp.buttons[BUTTONS.DPAD_RIGHT].pressed);
}

function drawStickBar(ctx, x, y, height, value) {
    ctx.strokeRect(x, y, 10, height);

    const v = Math.max(-1, Math.min(1, value || 0));  // clamp [-1,1]
    const center = height / 2;
    const offset = -v * center;                       // up → top
    const markerY = y + center + offset - 3;

    ctx.fillRect(x + 2, markerY, 6, 6);
}

function drawFaceButtons(ctx, centerX, centerY, gp) {
    const r = 10;

    ctx.save();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";

    // A (bottom)
    const aX = centerX;
    const aY = centerY + 20;
    drawCircleButton(ctx, aX, aY, r, gp.buttons[BUTTONS.A].pressed);
    ctx.fillText("A", aX, aY);

    // B (right)
    const bX = centerX + 20;
    const bY = centerY;
    drawCircleButton(ctx, bX, bY, r, gp.buttons[BUTTONS.B].pressed);
    ctx.fillText("B", bX, bY);

    // X (left)
    const xX = centerX - 20;
    const xY = centerY;
    drawCircleButton(ctx, xX, xY, r, gp.buttons[BUTTONS.X].pressed);
    ctx.fillText("X", xX, xY);

    // Y (top)
    const yX = centerX;
    const yY = centerY - 20;
    drawCircleButton(ctx, yX, yY, r, gp.buttons[BUTTONS.Y].pressed);
    ctx.fillText("Y", yX, yY);

    ctx.restore();
}
