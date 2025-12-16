import { drawAttitudeHUD, setAttitude } from "../attitudeHud.js";

function ensureCanvasSize(canvas) {
    const rect = canvas.getBoundingClientRect();
    if (canvas.width !== rect.width || canvas.height !== rect.height) {
        canvas.width = rect.width;
        canvas.height = rect.height;
    }
}

function drawTextBlock(ctx, x, y, lines) {
    ctx.save();
    ctx.font = "12px monospace";
    ctx.fillStyle = "lime";
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    let yy = y;
    for (const line of lines) {
        ctx.fillText(line, x, yy);
        yy += 14;
    }
    ctx.restore();
}

function drawDutyBar(ctx, x, y, w, h, value, label) {
    const v = Math.max(-1, Math.min(1, Number(value) || 0));

    ctx.save();
    ctx.strokeStyle = "lime";
    ctx.fillStyle = "lime";
    ctx.lineWidth = 1;

    ctx.strokeRect(x, y, w, h);

    // center line
    ctx.beginPath();
    ctx.moveTo(x + w / 2, y);
    ctx.lineTo(x + w / 2, y + h);
    ctx.stroke();

    const half = w / 2;
    const mag = Math.abs(v) * half;

    if (v >= 0) {
        ctx.fillRect(x + half, y + 2, mag, h - 4);
    } else {
        ctx.fillRect(x + half - mag, y + 2, mag, h - 4);
    }

    ctx.font = "10px monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "bottom";
    ctx.fillText(label, x + w / 2, y - 2);

    ctx.textBaseline = "top";
    ctx.fillText(v.toFixed(2), x + w / 2, y + h + 2);

    ctx.restore();
}

function drawVehicleDiagram(ctx, x, y, w, h, state) {
    // vehicle box
    ctx.save();
    ctx.strokeStyle = "lime";
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);

    // labels + duty bars
    // Motors: left/right mid
    const barW = w * 0.36;
    const barH = 18;

    const leftBarX = x + w * 0.08;
    const rightBarX = x + w * 0.56;

    const motorsY = y + h * 0.30;
    const propsY = y + h * 0.70;

    drawDutyBar(ctx, leftBarX, motorsY, barW, barH, state?.left_motor_duty, "MOTOR L");
    drawDutyBar(ctx, rightBarX, motorsY, barW, barH, state?.right_motor_duty, "MOTOR R");

    drawDutyBar(ctx, leftBarX, propsY, barW, barH, state?.left_propeller_duty, "PROP L");
    drawDutyBar(ctx, rightBarX, propsY, barW, barH, state?.right_propeller_duty, "PROP R");

    // front/back markers
    ctx.font = "10px monospace";
    ctx.fillStyle = "lime";
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    ctx.fillText("FRONT", x + w / 2, y + 4);
    ctx.textBaseline = "bottom";
    ctx.fillText("REAR", x + w / 2, y + h - 4);

    ctx.restore();
}

export function startHudLoop({ getState }) {
    const canvas = document.getElementById("hud");
    if (!canvas) return;

    const ctx = canvas.getContext("2d");

    function frame() {
        ensureCanvasSize(canvas);
        const W = canvas.width;
        const H = canvas.height;

        ctx.clearRect(0, 0, W, H);

        const s = getState?.() || {};

        // attitude from server telemetry
        setAttitude(s.pitch ?? 0, s.roll ?? 0);
        // draw attitude instrument (center-ish)
        drawAttitudeHUD(ctx, W, H);

        // text block (top-left)
        const speaking = !!s.client_speaking;
        drawTextBlock(ctx, 10, 10, [
            `GEAR: ${s.gear ?? "?"}`,
            `BUOYANCY: ${s.buoyancy ?? "?"}`,
            `SPEAKING: ${speaking ? "YES" : "NO"}`,
            `MOTOR_LIMIT: ${(Number(s.motor_limit) ?? 0).toFixed(2)}`,
            `PROP_LIMIT:  ${(Number(s.propeller_limit) ?? 0).toFixed(2)}`,
            `PITCH: ${(Number(s.pitch) ?? 0).toFixed(1)}°  ROLL: ${(Number(s.roll) ?? 0).toFixed(1)}°`,
            `VOLT: ${(Number(s.voltage) ?? 0).toFixed(2)}V`,
        ]);

        // vehicle diagram (bottom-left)
        drawVehicleDiagram(ctx, 10, H - 210, 340, 200, s);

        requestAnimationFrame(frame);
    }

    requestAnimationFrame(frame);
}
