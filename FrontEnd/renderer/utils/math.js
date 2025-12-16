export function clamp(x, lo, hi) {
    return Math.max(lo, Math.min(hi, x));
}
export function clamp01(x) {
    return clamp(x, 0, 1);
}
export function roundTo(x, places = 2) {
    const p = Math.pow(10, places);
    return Math.round(x * p) / p;
}

// Convert raw axis (-1..1) to drive (-1..1)
// invert Y: stick up => positive drive
export function axisToDrive(raw, deadzone = 0.1) {
    let v = -(raw ?? 0);
    if (Math.abs(v) < deadzone) v = 0;
    v = clamp(v, -1, 1);
    return roundTo(v, 2);
}

export function cycleIndex(i, n) {
    return (i % n + n) % n;
}
