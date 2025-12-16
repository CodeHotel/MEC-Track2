#!/usr/bin/env python3
# server.py
"""
Main aiohttp server:
- Global thread-safe VehicleData state
- Sensor loop (<=100Hz) updating pitch/roll/voltage
- WebRTC endpoints (via media/call_server.py): /offer, /health
- Normal servlet: POST /poll (writables only) + action application
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
import threading
import time
from dataclasses import fields
from typing import Any, Dict, Optional, Tuple

from aiohttp import web

# --- Make "media" importable as top-level modules (call_server imports `camera`, `audio`) ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MEDIA_DIR = os.path.join(BASE_DIR, "media")
if MEDIA_DIR not in sys.path:
    sys.path.insert(0, MEDIA_DIR)

# --- Project imports ---
from state import VehicleData, Gear, Buoyancy  # noqa: E402

from sensors import tilt as tilt_sensor  # noqa: E402
from sensors import voltage as vcc_sensor  # noqa: E402

from drivers.pwm import MotorPwmController  # noqa: E402
from drivers import servo as servo_driver  # noqa: E402

import call_server  # noqa: E402  (from media/)


log = logging.getLogger("server")

# ---------------------------
# Global thread-safe state
# ---------------------------

STATE_LOCK = threading.RLock()
STATE = VehicleData()

# Snapshot of last applied writable state (to suppress redundant actions)
_LAST_APPLIED_WRITABLES: Optional[Dict[str, Any]] = None
_LAST_APPLIED_BUOY_DUTY: float = 0.0  # for motors (4,5) buoyancy override


# ---------------------------
# Config
# ---------------------------

SENSOR_HZ_MAX = 100.0

# Servo angles
SERVO_ANGLE_BY_GEAR = {
    Gear.MAIN: 20.0,
    Gear.AUX: 105.0,
    Gear.SUBMERGE: 60.0,
}

# Buoyancy motor behavior (interpreting "+70" as +0.70 in [-1..1])
BUOY_DUTY_RISE = +0.70
BUOY_DUTY_FALL = -0.70

# Motor mapping requirement:
# motor1: left motor
# motor2: right motor
# motor5: left propeller
# motor6: right propeller
MOTOR_LEFT = 1
MOTOR_RIGHT = 2
PROP_LEFT = 5
PROP_RIGHT = 6

# Buoyancy motors as requested: motors 4 and 5
# NOTE: This conflicts with "motor5 is left propeller" if both are commanded.
# This implementation treats buoyancy as an override on motors 4 and 5.
BUOY_MOTOR_A = 4
BUOY_MOTOR_B = 3


# ---------------------------
# Utilities
# ---------------------------

_WRITABLE_KEYS = {
    "gear",
    "motor_limit",
    "left_motor_drive",
    "right_motor_drive",
    "buoyancy",
    "propeller_limit",
    "left_propeller_drive",
    "right_propeller_drive",
    "client_speaking",
}

_INTERNAL_KEYS = {"validate", "_ranges"}


def _enum_from_value(enum_cls, v: Any):
    if isinstance(v, enum_cls):
        return v
    if isinstance(v, str):
        s = v.strip().lower()
        for item in enum_cls:
            if item.value == s:
                return item
    raise ValueError(f"Invalid {enum_cls.__name__}: {v!r}")


def _coerce_writable_patch(patch: Dict[str, Any]) -> Dict[str, Any]:
    """Validate + coerce patch JSON into proper types for VehicleData writable fields."""
    out: Dict[str, Any] = {}
    for k, v in patch.items():
        if k not in _WRITABLE_KEYS:
            raise ValueError(f"Unknown/readonly field: {k}")

        if k == "gear":
            out[k] = _enum_from_value(Gear, v)
        elif k == "buoyancy":
            out[k] = _enum_from_value(Buoyancy, v)
        elif k == "client_speaking":
            out[k] = bool(v)
        else:
            # float fields
            out[k] = float(v)
    return out


def _state_to_public_dict(s: VehicleData) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for f in fields(s):
        if f.name in _INTERNAL_KEYS:
            continue
        val = getattr(s, f.name)
        if isinstance(val, (Gear, Buoyancy)):
            d[f.name] = val.value
        else:
            d[f.name] = val
    return d


def _snapshot_writables(s: VehicleData) -> Dict[str, Any]:
    return {k: getattr(s, k) for k in _WRITABLE_KEYS}


# ---------------------------
# Hardware wrapper
# ---------------------------

class Hardware:
    def __init__(self):
        self.motors = MotorPwmController()  # uses defaults; adjust here if needed

        # For audio volume control helpers, we use the same devices as WebRTC cfg by default.
        # These can be overridden via env vars if you like.
        self.capture_dev = os.getenv("CAPTURE_DEV", "hw:2,0")
        self.playback_dev = os.getenv("PLAYBACK_DEV", "hw:1,0")

        # audio helpers live in media/audio.py, imported by call_server;
        # since media/ is on sys.path, import audio directly.
        import audio as audio_mod  # type: ignore
        self.audio = audio_mod

    def set_servo_for_gear(self, gear: Gear) -> None:
        angle = SERVO_ANGLE_BY_GEAR.get(gear, 20.0)
        try:
            servo_driver.set_angle(angle)
        except Exception:
            log.exception("servo.set_angle(%s) failed", angle)

    def set_motor_duty(self, motor_index: int, duty: float) -> None:
        """duty in [-1..1]"""
        try:
            self.motors.set_motor(motor_index, float(duty))
        except Exception:
            log.exception("motors.set_motor(%s, %s) failed", motor_index, duty)

    def set_client_speaking_mode(self, client_speaking: bool) -> None:
        """
        Requirement:
        - if true: mute mic + speaker 100%
        - if false: opposite (mic 100%, speaker 0%)
        """
        try:
            if client_speaking:
                self.audio.set_mic_volume(self.capture_dev, 0)
                self.audio.set_speaker_volume(self.playback_dev, 100)
            else:
                self.audio.set_mic_volume(self.capture_dev, 100)
                self.audio.set_speaker_volume(self.playback_dev, 0)
        except Exception:
            log.exception("Failed setting ALSA volumes for client_speaking=%s", client_speaking)

    def cleanup(self) -> None:
        try:
            self.motors.cleanup()
        except Exception:
            pass
        try:
            tilt_sensor.close()
        except Exception:
            pass


HW: Optional[Hardware] = None


# ---------------------------
# Sensor loop thread
# ---------------------------

class SensorLoop(threading.Thread):
    def __init__(self, stop_event: threading.Event):
        super().__init__(daemon=True)
        self.stop_event = stop_event

    def run(self) -> None:
        period = 1.0 / max(1.0, SENSOR_HZ_MAX)
        next_t = time.monotonic()

        # read voltage slower but still update in same loop
        vcc_every_n = 10  # ~10Hz if loop is 100Hz
        i = 0

        while not self.stop_event.is_set():
            now = time.monotonic()
            if now < next_t:
                time.sleep(min(0.005, next_t - now))
                continue

            next_t += period
            i += 1

            pitch = roll = None
            vcc = None

            # Tilt (BMI270)
            try:
                pitch, roll = tilt_sensor.read_angle()
            except Exception:
                # keep loop alive; just log occasionally
                log.debug("tilt.read_angle failed", exc_info=True)

            # Voltage (ADS1115)
            if i % vcc_every_n == 0:
                try:
                    vcc = vcc_sensor.read_vcc5v(i2c_bus=1)
                except Exception:
                    log.debug("voltage.read_vcc5v failed", exc_info=True)

            if pitch is not None and roll is not None or vcc is not None:
                with STATE_LOCK:
                    if pitch is not None and roll is not None:
                        STATE.pitch = float(pitch)
                        STATE.roll = float(roll)
                    if vcc is not None:
                        STATE.voltage = float(vcc)


# ---------------------------
# /poll logic (actions)
# ---------------------------

def _apply_poll_patch_and_compute_actions(patch: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Applies patch to STATE (writables) atomically and returns:
      (new_writables_snapshot, actions_dict)

    actions_dict contains derived actuator commands that should be executed,
    already computed using *updated* values from the patch (dependency rule).
    """
    global _LAST_APPLIED_WRITABLES, _LAST_APPLIED_BUOY_DUTY

    with STATE_LOCK:
        old_w = _snapshot_writables(STATE)

        # Create "new" view by starting from old and applying patch
        new_w = dict(old_w)
        new_w.update(patch)

        # If no actual change in writables, do nothing
        if _LAST_APPLIED_WRITABLES is not None:
            # compare against last applied, not merely current (robust to partial writes)
            if all(new_w.get(k) == _LAST_APPLIED_WRITABLES.get(k) for k in _WRITABLE_KEYS):
                return new_w, {"noop": True}

        # Apply writables to STATE using updated view
        for k, v in new_w.items():
            setattr(STATE, k, v)

        # Compute actuator duties using updated (new) values
        motor_limit = float(new_w["motor_limit"])
        prop_limit = float(new_w["propeller_limit"])

        lm_drive = float(new_w["left_motor_drive"])
        rm_drive = float(new_w["right_motor_drive"])
        lp_drive = float(new_w["left_propeller_drive"])
        rp_drive = float(new_w["right_propeller_drive"])

        lm_duty = motor_limit * lm_drive
        rm_duty = motor_limit * rm_drive
        lp_duty = prop_limit * lp_drive
        rp_duty = prop_limit * rp_drive

        # Buoyancy override duty (motors 4,5)
        buoy = new_w["buoyancy"]
        buoy_duty = 0.0
        if buoy == Buoyancy.RISE:
            buoy_duty = BUOY_DUTY_RISE
        elif buoy == Buoyancy.FALL:
            buoy_duty = BUOY_DUTY_FALL
        else:
            buoy_duty = 0.0

        actions: Dict[str, Any] = {
            "noop": False,
            "gear": new_w["gear"],
            "client_speaking": bool(new_w["client_speaking"]),
            "duties": {
                "left_motor": lm_duty,
                "right_motor": rm_duty,
                "left_propeller": lp_duty,
                "right_propeller": rp_duty,
            },
            "buoy_duty": buoy_duty,
        }

        # Decide whether each action is actually required (change-only rule)
        # Compare to last applied snapshot if present, otherwise treat as changed.
        last = _LAST_APPLIED_WRITABLES

        def changed(key: str) -> bool:
            return last is None or new_w[key] != last.get(key)

        # Gear -> servo
        actions["do_servo"] = changed("gear")

        # Motor/prop actions depend on both limit and drive (dependency rule)
        actions["do_left_motor"] = (last is None) or (float(last.get("motor_limit", 0)) * float(last.get("left_motor_drive", 0)) != lm_duty)
        actions["do_right_motor"] = (last is None) or (float(last.get("motor_limit", 0)) * float(last.get("right_motor_drive", 0)) != rm_duty)
        actions["do_left_prop"] = (last is None) or (float(last.get("propeller_limit", 0)) * float(last.get("left_propeller_drive", 0)) != lp_duty)
        actions["do_right_prop"] = (last is None) or (float(last.get("propeller_limit", 0)) * float(last.get("right_propeller_drive", 0)) != rp_duty)

        # Buoyancy override: track by duty
        actions["do_buoy"] = (last is None) or (buoy_duty != _LAST_APPLIED_BUOY_DUTY)

        # ClientSpeaking -> ALSA volumes
        actions["do_audio_mode"] = changed("client_speaking")

        # Update "last applied" trackers
        _LAST_APPLIED_WRITABLES = dict(new_w)
        _LAST_APPLIED_BUOY_DUTY = float(buoy_duty)

        return new_w, actions


async def poll_handler(request: web.Request) -> web.Response:
    if request.content_type not in ("application/json", "application/json; charset=utf-8"):
        # still try to parse; many clients omit charset correctly
        pass

    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("JSON body must be an object")
        patch = _coerce_writable_patch(payload)
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)

    # Apply patch + compute actions atomically
    _new_w, actions = _apply_poll_patch_and_compute_actions(patch)

    # Execute actions (outside lock)
    if not actions.get("noop", False):
        assert HW is not None

        if actions.get("do_servo"):
            HW.set_servo_for_gear(actions["gear"])

        duties = actions["duties"]
        if actions.get("do_left_motor"):
            HW.set_motor_duty(MOTOR_LEFT, duties["left_motor"])
        if actions.get("do_right_motor"):
            HW.set_motor_duty(MOTOR_RIGHT, duties["right_motor"])
        if actions.get("do_left_prop"):
            HW.set_motor_duty(PROP_LEFT, duties["left_propeller"])
        if actions.get("do_right_prop"):
            HW.set_motor_duty(PROP_RIGHT, duties["right_propeller"])

        # Buoyancy override motors
        if actions.get("do_buoy"):
            buoy_duty = float(actions["buoy_duty"])
            HW.set_motor_duty(BUOY_MOTOR_A, buoy_duty)
            HW.set_motor_duty(BUOY_MOTOR_B, buoy_duty)

        if actions.get("do_audio_mode"):
            HW.set_client_speaking_mode(bool(actions["client_speaking"]))

        # Update readonly duty fields in STATE for telemetry
        with STATE_LOCK:
            STATE.left_motor_duty = float(duties["left_motor"])
            STATE.right_motor_duty = float(duties["right_motor"])
            STATE.left_propeller_duty = float(duties["left_propeller"])
            STATE.right_propeller_duty = float(duties["right_propeller"])
            # buoy motors don't have dedicated fields in VehicleData; keep as-is

    # Respond with full state snapshot
    with STATE_LOCK:
        out = _state_to_public_dict(STATE)
    return web.json_response({"ok": True, "state": out})


# ---------------------------
# App setup / lifecycle
# ---------------------------

@web.middleware
async def error_middleware(request: web.Request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except Exception:
        log.exception("Unhandled error in request %s %s", request.method, request.path)
        return web.json_response({"ok": False, "error": "internal_server_error"}, status=500)


async def on_startup(app: web.Application):
    log.info("Server startup")
    # Sensor loop starts in main() before app.run, but keep hook in case you reorganize.


async def on_cleanup(app: web.Application):
    log.info("Server cleanup")
    # Stop sensor thread + hardware cleanup happens in main() finally-block.


def make_app() -> web.Application:
    app = web.Application(middlewares=[error_middleware])
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    # Normal servlet
    app.router.add_post("/poll", poll_handler)

    # WebRTC servlets (/health, /offer)
    webrtc_cfg = call_server.WebRtcConfig(
        width=int(os.getenv("WEBRTC_W", "640")),
        height=int(os.getenv("WEBRTC_H", "480")),
        fps=int(os.getenv("WEBRTC_FPS", "60")),
        bitrate_kbps=int(os.getenv("WEBRTC_BITRATE_KBPS", "1800")),
        force_vp8=(os.getenv("WEBRTC_FORCE_VP8", "1") != "0"),
        enable_video=(os.getenv("WEBRTC_VIDEO", "1") != "0"),
        enable_audio=(os.getenv("WEBRTC_AUDIO", "1") != "0"),
        capture_dev=os.getenv("CAPTURE_DEV", "hw:2,0"),
        playback_dev=os.getenv("PLAYBACK_DEV", "hw:1,0"),
        single_client=(os.getenv("WEBRTC_SINGLE_CLIENT", "1") != "0"),
    )
    call_server.install(app, webrtc_cfg)

    return app


def main():
    global HW

    logging.basicConfig(
        level=os.getenv("LOGLEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    # Hardware init
    HW = Hardware()

    # Start sensor loop
    stop_evt = threading.Event()
    sensor_thread = SensorLoop(stop_evt)
    sensor_thread.start()

    # aiohttp server
    app = make_app()

    # Run web server (supports ctrl+c)
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8080"))

    runner = web.AppRunner(app)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    async def _run():
        await runner.setup()
        site = web.TCPSite(runner, host=host, port=port)
        await site.start()
        log.info("Listening on http://%s:%d", host, port)

        # Wait forever, until signal triggers cancellation
        forever = asyncio.Event()
        await forever.wait()

    task = loop.create_task(_run())

    def _shutdown():
        if not task.done():
            task.cancel()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _shutdown)
        except NotImplementedError:
            # Windows / limited envs
            pass

    try:
        loop.run_until_complete(task)
    except asyncio.CancelledError:
        pass
    finally:
        # Stop server
        try:
            loop.run_until_complete(runner.cleanup())
        except Exception:
            pass

        # Stop sensor thread
        stop_evt.set()
        sensor_thread.join(timeout=1.0)

        # Hardware cleanup
        if HW is not None:
            HW.cleanup()

        try:
            loop.stop()
            loop.close()
        except Exception:
            pass

        log.info("Shutdown complete")


if __name__ == "__main__":
    main()
