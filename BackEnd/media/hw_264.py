# media/hw_h264.py
"""
Force aiortc H.264 encoding to use Raspberry Pi V4L2 M2M encoder ("h264_v4l2m2m")
when available.

This is best-effort:
- If patching fails (aiortc internals differ), it logs and returns False.
- If 'h264_v4l2m2m' can't be created via PyAV, it logs and returns False.
"""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger("hw_h264")


def _is_codec_usable(codec_name: str) -> bool:
    try:
        import av  # PyAV
        _ = av.CodecContext.create(codec_name, "w")
        return True
    except Exception as e:
        log.warning("Codec not usable via PyAV: %s (%s)", codec_name, e)
        return False


def enable_h264_v4l2m2m() -> bool:
    """
    Try to patch aiortc's H264Encoder to use h264_v4l2m2m.

    Returns:
        True if something was patched successfully, else False.
    """
    HW = "h264_v4l2m2m"
    if not _is_codec_usable(HW):
        return False

    try:
        import av  # noqa: F401
        from aiortc.codecs import h264 as h264_mod
    except Exception:
        log.exception("Cannot import aiortc.codecs.h264")
        return False

    # 1) Patch module-level "codec name" constants if present
    patched_any = False
    for name in (
        "H264_CODEC",
        "H264_ENCODER",
        "DEFAULT_H264_ENCODER",
        "DEFAULT_CODEC",
        "DEFAULT_ENCODER",
        "H264_ENCODER_NAME",
    ):
        try:
            v = getattr(h264_mod, name)
            if isinstance(v, str) and v in ("h264", "libx264", "h264_omx"):
                setattr(h264_mod, name, HW)
                log.info("Patched aiortc.codecs.h264.%s = %s", name, HW)
                patched_any = True
        except Exception:
            pass

    # 2) Patch H264Encoder methods if present
    try:
        H264Encoder = h264_mod.H264Encoder  # type: ignore[attr-defined]
    except Exception:
        log.warning("aiortc.codecs.h264.H264Encoder not found; cannot patch class")
        return patched_any

    # Helper: try replacing an attribute that looks like a codec context
    def _swap_context(self: Any) -> bool:
        try:
            import av
            # Common attribute names across versions / forks:
            for attr in ("codec", "_codec", "codec_ctx", "_codec_ctx", "ctx", "_ctx"):
                if hasattr(self, attr):
                    try:
                        setattr(self, attr, av.CodecContext.create(HW, "w"))
                        log.info("Replaced encoder context on self.%s with %s", attr, HW)
                        return True
                    except Exception:
                        continue
        except Exception:
            return False
        return False

    # Patch known factory methods if present.
    for meth_name in ("_create_encoder", "_create", "_open", "_make_codec"):
        if hasattr(H264Encoder, meth_name):
            orig = getattr(H264Encoder, meth_name)

            def _wrapped(self, *args, __orig=orig, **kwargs):
                # Prefer HW context
                try:
                    import av
                    ctx = av.CodecContext.create(HW, "w")
                    return ctx
                except Exception:
                    # Fall back to original behavior if HW init fails
                    return __orig(self, *args, **kwargs)

            try:
                setattr(H264Encoder, meth_name, _wrapped)
                log.info("Patched H264Encoder.%s to return %s CodecContext", meth_name, HW)
                patched_any = True
                # If one of these is actually used, great. Keep patching others harmlessly.
            except Exception:
                pass

    # Patch __init__ as a last resort: after original init, try swapping context attribute.
    try:
        orig_init = H264Encoder.__init__

        def __init__(self, *args, **kwargs):
            orig_init(self, *args, **kwargs)
            _swap_context(self)

        H264Encoder.__init__ = __init__  # type: ignore[assignment]
        log.info("Patched H264Encoder.__init__ to attempt swapping codec context to %s", HW)
        patched_any = True
    except Exception:
        pass

    if not patched_any:
        log.warning("No aiortc H264 patch points matched; HW encoder may not be used.")
    return patched_any
