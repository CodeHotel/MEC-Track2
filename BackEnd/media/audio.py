"""! @file audio.py
@brief ALSA audio send (Pi mic -> PC) and receive/playback (PC -> Pi speaker) via aiortc.

Also includes ALSA volume helpers (mic input + speaker output) using 'amixer'
(alsa-utils). Controls vary by device; helpers try common control names.
"""

import asyncio
import inspect
import logging
import re
import subprocess
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

from aiortc import RTCPeerConnection
from aiortc.contrib.media import MediaPlayer, MediaRecorder

log = logging.getLogger("audio")


# ---------------------- ALSA volume helpers ----------------------

def _alsa_card_from_device(dev: str) -> Optional[int]:
    """! @brief Extract ALSA card index from strings like 'hw:2,0' / 'plughw:1,0'.
    @return card index or None if not parseable.
    """
    m = re.search(r"(?:^|:)(?:plughw|hw):(\d+),(\d+)", dev)
    if not m:
        return None
    return int(m.group(1))


def _run_amixer(card: Optional[int], args: Sequence[str]) -> subprocess.CompletedProcess:
    """! @brief Run amixer with optional '-c <card>'."""
    cmd = ["amixer"]
    if card is not None:
        cmd += ["-c", str(card)]
    cmd += list(args)
    return subprocess.run(cmd, capture_output=True, text=True)


def _parse_first_percent(amixer_output: str) -> Optional[int]:
    """! @brief Parse the first 'NN%' found in amixer output."""
    m = re.search(r"(\d{1,3})%", amixer_output)
    if not m:
        return None
    v = int(m.group(1))
    return max(0, min(100, v))


def _try_controls_get(card: Optional[int], controls: Sequence[str]) -> Optional[Tuple[str, int]]:
    for ctl in controls:
        p = _run_amixer(card, ["sget", ctl])
        if p.returncode == 0:
            v = _parse_first_percent(p.stdout)
            if v is not None:
                return (ctl, v)
    return None


def _try_controls_set(card: Optional[int], controls: Sequence[str], percent: int, capture: bool) -> Optional[str]:
    percent = max(0, min(100, int(percent)))
    for ctl in controls:
        args = ["sset", ctl, f"{percent}%"]
        if capture:
            # Many capture controls need "cap" to enable capture switch.
            args += ["cap"]
        p = _run_amixer(card, args)
        if p.returncode == 0:
            return ctl
    return None


def get_mic_volume(capture_dev: str, controls: Sequence[str] = ("Capture", "Mic", "Input Gain")) -> Optional[int]:
    """! @brief Get mic/capture volume percent using common ALSA control names.
    @param capture_dev ALSA capture device string (e.g. 'hw:2,0')
    @param controls ALSA mixer control names to try, in order
    @return volume percent (0..100) or None if not found
    """
    card = _alsa_card_from_device(capture_dev)
    r = _try_controls_get(card, controls)
    return r[1] if r else None


def set_mic_volume(capture_dev: str, percent: int, controls: Sequence[str] = ("Capture", "Mic", "Input Gain")) -> Optional[str]:
    """! @brief Set mic/capture volume percent using common ALSA control names.
    @return the control name that succeeded, or None if none worked
    """
    card = _alsa_card_from_device(capture_dev)
    return _try_controls_set(card, controls, percent, capture=True)


def get_speaker_volume(playback_dev: str, controls: Sequence[str] = ("PCM", "Speaker", "Master")) -> Optional[int]:
    """! @brief Get speaker/playback volume percent using common ALSA control names."""
    card = _alsa_card_from_device(playback_dev)
    r = _try_controls_get(card, controls)
    return r[1] if r else None


def set_speaker_volume(playback_dev: str, percent: int, controls: Sequence[str] = ("PCM", "Speaker", "Master")) -> Optional[str]:
    """! @brief Set speaker/playback volume percent using common ALSA control names.
    @return the control name that succeeded, or None if none worked
    """
    card = _alsa_card_from_device(playback_dev)
    return _try_controls_set(card, controls, percent, capture=False)


# ---------------------- aiortc audio plumbing ----------------------

@dataclass(frozen=True)
class AudioConfig:
    """! @brief ALSA device configuration."""
    capture: str  # e.g. "hw:2,0"
    playback: str  # e.g. "hw:1,0"


async def _maybe_await(x):
    """! @brief Await if needed (handles aiortc versions where stop() may be sync/async)."""
    if x is None:
        return
    if inspect.isawaitable(x):
        await x


class AudioIO:
    """! @brief Owns ALSA capture MediaPlayer and playback MediaRecorder for one session."""

    def __init__(self, cfg: AudioConfig):
        self.cfg = cfg
        self.player: Optional[MediaPlayer] = None
        self.recorder: Optional[MediaRecorder] = None
        self.recorder_started = asyncio.Event()

    def attach_outgoing(self, pc: RTCPeerConnection) -> None:
        """! @brief Open ALSA capture and add outgoing audio track to PeerConnection.
        @note Do NOT force channels/sample_rate to avoid ALSA 'Invalid argument' errors.
        """
        try:
            self.player = MediaPlayer(self.cfg.capture, format="alsa")
            if self.player.audio:
                pc.addTrack(self.player.audio)
                log.info("Sending Pi mic from %s", self.cfg.capture)
            else:
                log.warning("No audio track from capture device %s", self.cfg.capture)
        except Exception:
            log.exception("Failed opening capture device %s", self.cfg.capture)

        try:
            self.recorder = MediaRecorder(self.cfg.playback, format="alsa")
            log.info("Prepared Pi playback to %s", self.cfg.playback)
        except Exception:
            log.exception("Failed opening playback device %s", self.cfg.playback)

    async def handle_incoming_audio(self, track) -> None:
        """! @brief When remote audio arrives, route it to ALSA playback."""
        if self.recorder is None:
            return

        self.recorder.addTrack(track)
        if not self.recorder_started.is_set():
            try:
                await self.recorder.start()
                self.recorder_started.set()
                log.info("Started playback to %s", self.cfg.playback)
            except Exception:
                log.exception("Failed to start playback recorder")

    async def stop(self) -> None:
        """! @brief Stop recorder/player safely."""
        try:
            if self.recorder is not None:
                await _maybe_await(self.recorder.stop())
        except Exception:
            pass
        try:
            if self.player is not None:
                await _maybe_await(self.player.stop())
        except Exception:
            pass
        self.player = None
        self.recorder = None
