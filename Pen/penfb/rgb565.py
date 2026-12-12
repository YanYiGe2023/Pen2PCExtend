#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RGB565 转换后端选择。"""

import sys

from PIL import Image, ImageChops

_CONV = None


def _py_conv(img):
    data = img.tobytes()
    out = bytearray(len(data) // 3 * 2)
    o = 0
    for i in range(0, len(data), 3):
        v = ((data[i] >> 3) << 11) | ((data[i + 1] >> 2) << 5) | (data[i + 2] >> 3)
        out[o] = v & 0xFF
        out[o + 1] = (v >> 8) & 0xFF
        o += 2
    return bytes(out)


def _make_lut_conv():
    lut_r_hi = bytes((v >> 3) << 3 for v in range(256))
    lut_g_hi = bytes((v >> 2) >> 3 for v in range(256))
    lut_g_lo = bytes(((v >> 2) & 7) << 5 for v in range(256))
    lut_b_lo = bytes(v >> 3 for v in range(256))

    def _conv(im):
        r, g, b = im.split()
        hi = ImageChops.add(r.point(lut_r_hi), g.point(lut_g_hi))
        lo = ImageChops.add(g.point(lut_g_lo), b.point(lut_b_lo))
        return Image.merge("LA", (lo, hi)).tobytes()

    return _conv


def get_converter():
    """按性能从高到低探测 RGB565 转换后端，返回 (名称, 函数)。"""
    global _CONV
    if _CONV:
        return _CONV

    probe = Image.new("RGB", (1, 1), (255, 0, 0))

    try:
        if probe.tobytes("raw", "BGR;16") == b"\x00\xf8":
            _CONV = ("PIL BGR;16", lambda im: im.tobytes("raw", "BGR;16"))
            return _CONV
    except Exception:
        pass

    try:
        lut_conv = _make_lut_conv()
        if lut_conv(probe) == b"\x00\xf8":
            _CONV = ("PIL-LUT", lut_conv)
            return _CONV
    except Exception as e:
        print(f"[conv] PIL-LUT 不可用: {e!r}", file=sys.stderr)

    try:
        import numpy as np

        def _np(im):
            a = np.frombuffer(im.tobytes(), dtype=np.uint8).reshape(-1, 3).astype(np.uint16)
            v = ((a[:, 0] >> 3) << 11) | ((a[:, 1] >> 2) << 5) | (a[:, 2] >> 3)
            return v.astype("<u2").tobytes()

        if _np(probe) == b"\x00\xf8":
            _CONV = ("numpy", _np)
            return _CONV
    except Exception:
        pass

    _CONV = ("python-loop", _py_conv)
    return _CONV
