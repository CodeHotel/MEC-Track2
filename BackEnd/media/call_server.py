"""! @file call_server.py
@brief WebRTC HTTP endpoints + route (servlet) registration for Pi.

Import this from your real main app and call install(app, cfg).
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Optional

from aiohttp import web
from aiortc import RTCPeerConnection, RTCSessionDescription, RTCRtpSender

from camera import PiCamGrabber, CameraTrack
from audio import AudioConfig, AudioIO

log = logging.getLogger("call_server")

# --- Best-effort: force H264 encoder to use v4l2m2m if available ---
try:
    from hw_h264 import enable_h264_v4l2m2m

    _HW_OK = enable_h264_v4l2m2m()
    log.info("HW H264 v4l2m2m patch applied=%s", _HW_OK)
except Exception:
    _HW_OK = False
    log.exception("HW H264 patch import/enable failed (will use default encoder)")


@dataclass
class WebRtcConfig:
    width: int = 640
    height: int = 480
    fps: int = 60
    bitrate_kbps: int = 1800

    # Codec preferences:
    prefer_h264: bool = True
    force_vp8: bool = False  # keep as fallback/testing

    enable_video: bool = True
    enable_audio: bool = True

    capture_dev: str = "hw:2,0"
    playback_dev: str = "hw:1,0"

    single_client: bool = True


def _sdp_bitrate(sdp: str, kbps: int) -> str:
    lines = sdp.splitlines()
    out = []
    for i, l in enumerate(lines):
        out.append(l)
        if l.startswith("m=video"):
            j = i + 1
            while j < len(lines) and lines[j].startswith("b="):
                j += 1
            out.append(f"b=AS:{kbps}")
    return "\r\n".join(out) + "\r\n"


def _cors_headers(request: web.Request) -> dict:
    origin = request.headers.get("Origin", "*")
    return {
        "Access-Control-Allow-Origin": origin,
        "Vary": "Origin",
        "Access-Control-Allow-Methods": "POST, OPTIONS, GET",
        "Access-Control-Allow-Headers": "Content-Type, Authorization",
        "Access-Control-Max-Age": "86400",
    }


@web.middleware
async def cors_middleware(request: web.Request, handler):
    if request.method == "OPTIONS":
        return web.Response(status=204, headers=_cors_headers(request))
    resp = await handler(request)
    resp.headers.update(_cors_headers(request))
    return resp


class _Session:
    def __init__(self, pc: RTCPeerConnection):
        self.pc = pc
        self.grabber: Optional[PiCamGrabber] = None
        self.audio: Optional[AudioIO] = None

    async def close(self, reason: str = ""):
        if reason:
            log.info("Cleanup: %s", reason)

        if self.grabber is not None:
            try:
                self.grabber.stop()
            except Exception:
                pass
            self.grabber = None

        if self.audio is not None:
            try:
                await self.audio.stop()
            except Exception:
                pass
            self.audio = None

        try:
            await self.pc.close()
        except Exception:
            pass


class WebRtcService:
    def __init__(self, cfg: WebRtcConfig):
        self.cfg = cfg
        self._lock = asyncio.Lock()
        self._active: Optional[_Session] = None

    async def close_active(self, reason: str = ""):
        if self._active is not None:
            s = self._active
            self._active = None
            await s.close(reason)

    async def health(self, request: web.Request):
        return web.json_response({"ok": True})

    def _prefer_codec(self, tx):
        """
        Set codec preferences for the video transceiver.
        Priority:
          1) H264 if cfg.prefer_h264
          2) VP8 if cfg.force_vp8
          3) otherwise default
        """
        caps = RTCRtpSender.getCapabilities("video")

        if self.cfg.prefer_h264:
            h264 = [c for c in caps.codecs if c.mimeType.lower() == "video/h264"]
            if h264:
                # Prefer packetization-mode=1 if present (common for browsers).
                def pmode(codec):
                    params = getattr(codec, "parameters", {}) or {}
                    return str(params.get("packetization-mode", ""))

                h264_p1 = [c for c in h264 if pmode(c) == "1"]
                if h264_p1:
                    h264 = h264_p1

                tx.setCodecPreferences(h264)
                log.info("Preferring codec: H264 (count=%d)", len(h264))
                return
            else:
                log.warning("H264 not found in sender capabilities; using default codecs")

        if self.cfg.force_vp8:
            vp8 = [c for c in caps.codecs if c.mimeType.lower() == "video/vp8"]
            if vp8:
                tx.setCodecPreferences([vp8[0]])
                log.info("Forcing codec: VP8")
                return
            else:
                log.warning("VP8 not found in sender capabilities; using default codecs")

    async def offer(self, request: web.Request):
        params = await request.json()
        offer_desc = RTCSessionDescription(sdp=params["sdp"], type=params["type"])

        async with self._lock:
            if self.cfg.single_client:
                await self.close_active("new offer (single_client)")

            pc = RTCPeerConnection()
            session = _Session(pc)
            if self.cfg.single_client:
                self._active = session

            log.info("New PeerConnection %s", id(pc))

            # Video (Pi -> PC)
            if self.cfg.enable_video:
                tx = pc.addTransceiver("video", direction="sendonly")

                # Prefer codecs (H264 for HW encode attempt)
                self._prefer_codec(tx)

                try:
                    g = PiCamGrabber(size=(self.cfg.width, self.cfg.height), fps=self.cfg.fps)
                    g.start()
                    session.grabber = g
                    tx.sender.replaceTrack(CameraTrack(g, self.cfg.fps))
                    log.info(
                        "Camera started %dx%d@%d (YUV420 -> yuv420p)",
                        self.cfg.width,
                        self.cfg.height,
                        self.cfg.fps,
                    )
                except Exception as e:
                    await session.close(f"camera start failed: {e}")
                    if self._active is session:
                        self._active = None
                    return web.Response(status=500, text=f"Camera start failed: {e}")

            # Audio (optional bidirectional)
            if self.cfg.enable_audio:
                session.audio = AudioIO(
                    AudioConfig(
                        capture=self.cfg.capture_dev,
                        playback=self.cfg.playback_dev,
                    )
                )
                session.audio.attach_outgoing(pc)

                @pc.on("track")
                async def on_track(track):
                    log.info("Track received: %s", track.kind)
                    if track.kind == "audio" and session.audio is not None:
                        await session.audio.handle_incoming_audio(track)

            @pc.on("connectionstatechange")
            async def on_state_change():
                s = pc.connectionState
                log.info("connectionState=%s", s)
                if s in ("failed", "disconnected", "closed"):
                    if self._active is session:
                        self._active = None
                    await session.close(f"state={s}")

            await pc.setRemoteDescription(offer_desc)
            answer = await pc.createAnswer()

            if self.cfg.enable_video and self.cfg.bitrate_kbps > 0:
                answer = RTCSessionDescription(
                    sdp=_sdp_bitrate(answer.sdp, self.cfg.bitrate_kbps),
                    type=answer.type,
                )

            await pc.setLocalDescription(answer)
            return web.json_response({"sdp": pc.localDescription.sdp, "type": pc.localDescription.type})

    async def on_shutdown(self, app: web.Application):
        await self.close_active("server shutdown")


def install(app: web.Application, cfg: WebRtcConfig) -> WebRtcService:
    svc = WebRtcService(cfg)
    app.middlewares.append(cors_middleware)

    app.router.add_get("/health", svc.health)
    app.router.add_route("*", "/offer", svc.offer)

    app.on_shutdown.append(svc.on_shutdown)
    app["webrtc_service"] = svc
    return svc
