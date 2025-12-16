// attitudeHud.js
// Artificial horizon + attitude indicator
//
// Server conventions:
//  - pitch (deg):  + nose up, - nose down
//  - roll  (deg):  + CCW (tilt left), - CW (tilt right)
//
// NOTE: This HUD drawing implementation was originally written assuming:
//   roll > 0 => right wing down
// To preserve correct visuals with the existing rotation math, we invert roll on input.

let pitchDeg = 0;
let rollDeg  = 0;

/**
 * Update attitude state (degrees).
 * Server: pitch + = nose up, roll + = CCW / tilt left.
 * Internally: roll is inverted to match the HUD's original sign convention.
 */
export function setAttitude(pitch, roll) {
    pitchDeg = Number(pitch) || 0;

    // invert roll: server +CCW(left-tilt) -> internal - (so horizon tilts left correctly)
    const serverRoll = Number(roll) || 0;
    rollDeg = -serverRoll;
}

/**
 * Draw the attitude instrument into the canvas context.
 * Caller is responsible for clearing the canvas beforehand.
 */
export function drawAttitudeHUD(ctx, w, h) {
    if (!ctx) return;

    const cx = w / 2;
    const cy = h / 2;

    // Main instrument radius
    const radius = Math.min(w, h) * 0.30;

    // Pitch ladder scale:
    // Use the "older" feel: decent spacing, and we allow lines up to ±90°
    const pitchScale = (radius * 0.8) / 30; // more pixels per degree

    const rollRad     = (rollDeg || 0) * Math.PI / 180;
    const pitchOffset = (pitchDeg || 0) * pitchScale;

    // Smaller center circle
    const centerCircleR = radius * 0.14;

    // Single spacing value, used for BOTH:
    //  - distance from circle edge to horizon line
    //  - distance from circle edge to cross endpoints
    const spacing = centerCircleR * 0.35;

    // Horizon must stop before circle: line starts at ±(centerCircleR + spacing)
    const horizonInnerGap = centerCircleR + spacing;
    const horizonHalfLen  = radius * 1.3; // half-length of horizon outside center

    // Cross inside circle: endpoints at (centerCircleR - spacing)
    const crossLen = centerCircleR - spacing;

    // --------------------------------
    // MOVING HORIZON + PITCH LADDER
    // --------------------------------
    ctx.save();
    ctx.translate(cx, cy);
    // internal roll convention: positive roll => right wing down => horizon tilts right
    ctx.rotate(-rollRad);

    ctx.strokeStyle = "lime";
    ctx.fillStyle   = "lime";
    ctx.lineWidth   = 2;

    const y = pitchOffset; // horizon vertical offset

    // Horizon: continuous outside the center, but with a symmetrical gap
    // so it never enters the circle.
    ctx.beginPath();
    ctx.moveTo(-horizonHalfLen, y);
    ctx.lineTo(-horizonInnerGap, y);
    ctx.moveTo(horizonInnerGap,  y);
    ctx.lineTo(horizonHalfLen,   y);
    ctx.stroke();

    // Pitch ladder: many parallel lines up to ±90°.
    // Spacing (pixels per degree) same as before; extra lines may go off-screen.
    ctx.font = "10px monospace";

    for (let deg = -90; deg <= 90; deg += 5) {
        if (deg === 0) continue; // main horizon already drawn

        const yy = pitchOffset + (deg * pitchScale);

        // base length; longer at 10° multiples
        const baseLen = 18;
        const extra   = (Math.abs(deg) % 10 === 0) ? 8 : 0;
        const halfLen = baseLen + extra;

        ctx.beginPath();
        ctx.moveTo(-halfLen, yy);
        ctx.lineTo( halfLen, yy);
        ctx.stroke();

        // Label only every 10°
        if (Math.abs(deg) % 10 === 0) {
            ctx.fillText(String(deg), halfLen + 4, yy + 3);
        }
    }

    ctx.restore();

    // --------------------------------
    // FIXED FOREGROUND: PARTIAL CIRCLE + ROLL TICKS + CENTER CROSS
    // --------------------------------
    ctx.save();
    ctx.translate(cx, cy);
    ctx.strokeStyle = "lime";
    ctx.fillStyle   = "lime";
    ctx.lineWidth   = 2;

    // Partial circle: left and right arcs only, missing top & bottom
    const gapAngle = Math.PI / 6; // 30° gap near top/bottom

    // Right arc (vertical span, excluding gaps)
    ctx.beginPath();
    ctx.arc(0, 0, radius, -Math.PI / 2 + gapAngle, Math.PI / 2 - gapAngle);
    ctx.stroke();

    // Left arc
    ctx.beginPath();
    ctx.arc(0, 0, radius, Math.PI / 2 + gapAngle, 3 * Math.PI / 2 - gapAngle);
    ctx.stroke();

    // Roll gradations: more lines, with labels, on upper and lower arc sections.
    // We'll use roll angles at 0, ±15, ±30, ±45, ±60, ±75.
    const rollTicksDeg = [-75, -60, -45, -30, -15, 0, 15, 30, 45, 60, 75];

    rollTicksDeg.forEach(deg => {
        // 0° at top, positive to the right
        const ang = (deg - 90) * Math.PI / 180;

        const innerR = radius;
        const outerR = radius + 10;

        const xInner = innerR * Math.cos(ang);
        const yInner = innerR * Math.sin(ang);
        const xOuter = outerR * Math.cos(ang);
        const yOuter = outerR * Math.sin(ang);

        // Tick line
        ctx.beginPath();
        ctx.moveTo(xInner, yInner);
        ctx.lineTo(xOuter, yOuter);
        ctx.stroke();

        // Labels at 15° increments except 0°
        if (deg !== 0 && Math.abs(deg) % 15 === 0) {
            const labelR = outerR + 10;
            const xLabel = labelR * Math.cos(ang);
            const yLabel = labelR * Math.sin(ang);

            ctx.font = "9px monospace";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(String(Math.abs(deg)), xLabel, yLabel);
        }
    });

    // Cross INSIDE the circle, smaller than circle:
    // endpoints at centerCircleR - spacing, leaving equal spacing to circle edge.
    ctx.beginPath();
    // Horizontal arm
    ctx.moveTo(-crossLen, 0);
    ctx.lineTo( crossLen, 0);
    // Vertical arm
    ctx.moveTo(0, -crossLen);
    ctx.lineTo(0,  crossLen);
    ctx.stroke();

    // Center circle (smaller than before)
    ctx.beginPath();
    ctx.arc(0, 0, centerCircleR, 0, Math.PI * 2);
    ctx.stroke();

    ctx.restore();
}
