export const PI_HOST = "172.20.10.10";
export const PI_PORT = 8080;

export const BASE_URL = `http://${PI_HOST}:${PI_PORT}`;
export const POLL_URL = `${BASE_URL}/poll`;
export const OFFER_URL = `${BASE_URL}/offer`;
export const HEALTH_URL = `${BASE_URL}/health`;

export const CONTROL_PERIOD_MS = 20; // 50 Hz (every 20ms)
