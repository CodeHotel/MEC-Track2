"""! @file camera.py
@brief Picamera2 YUV420 grabber + aiortc VideoStreamTrack (zero colorspace conversion).

This module keeps the most recent YUV420 frame from Picamera2 and exposes it as a
VideoStreamTrack producing yuv420p frames for aiortc/PyAV encoders.
"""

import threading
import time
from typing import Optional, Tuple

import numpy as np
from aiortc.mediastreams import VideoStreamTrack
from av import VideoFrame
from picamera2 import Picamera2


class PiCamGrabber:
    """! @brief Background Picamera2 grabber that keeps the freshest YUV420 frame."""

    def __init__(self, size: Tuple[int, int], fps: int):
        self.picam = Picamera2()
        self.size = size
        self.fps = fps

        self.running = False
        self.thread: Optional[threading.Thread] = None
        self.lock = threading.Lock()
        self.latest: Optional[Tuple[np.ndarray, float]] = None  # (yuv420p_2d, timestamp)

        cfg = self.picam.create_video_configuration(
            main={"size": size, "format": "YUV420"},
            controls={"FrameRate": fps},
        )
        self.picam.configure(cfg)

    def start(self) -> None:
        self.picam.start()
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self) -> None:
        w, h = self.size
        yuv_rows = h + h // 2
        while self.running:
            try:
                arr = self.picam.capture_array("main")
                if not arr.flags["C_CONTIGUOUS"]:
                    arr = np.ascontiguousarray(arr)

                if arr.dtype != np.uint8 or arr.shape != (yuv_rows, w):
                    time.sleep(0.001)
                    continue

                with self.lock:
                    self.latest = (arr, time.time())
            except Exception:
                time.sleep(0.002)

    def get_latest(self) -> Optional[Tuple[np.ndarray, float]]:
        with self.lock:
            return self.latest

    def stop(self) -> None:
        self.running = False
        if self.thread:
            self.thread.join(timeout=1.0)
            self.thread = None
        try:
            self.picam.stop()
        except Exception:
            pass
        try:
            self.picam.close()
        except Exception:
            pass


class CameraTrack(VideoStreamTrack):
    """! @brief aiortc VideoStreamTrack fed by PiCamGrabber."""

    kind = "video"

    def __init__(self, grabber: PiCamGrabber, fps: int):
        super().__init__()
        self.g = grabber
        self.interval = 1.0 / max(1, int(fps))

    async def recv(self) -> VideoFrame:
        await self.next_timestamp()
        await __import__("asyncio").sleep(self.interval)

        item = self.g.get_latest()
        w, h = self.g.size

        if item is None:
            yuv = np.zeros((h + h // 2, w), dtype=np.uint8)
        else:
            yuv, _t = item

        frame = VideoFrame.from_ndarray(yuv, format="yuv420p")
        frame.pts, frame.time_base = await self.next_timestamp()
        return frame
