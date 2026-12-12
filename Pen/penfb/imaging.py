#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pillow 相关工具：方向转置、字体与文本测量。"""

import os

from PIL import Image, ImageFont

_TRANSVERSE = getattr(getattr(Image, "Transpose", Image), "TRANSVERSE", None)

ORIENT_MAP = {
    "none": Image.TRANSPOSE,
    "h": Image.ROTATE_90,
    "v": Image.ROTATE_270,
}
if _TRANSVERSE is not None:
    ORIENT_MAP["hv"] = _TRANSVERSE


def orient_transpose(img, flip):
    """把 apply_orient(flip) + Image.TRANSPOSE 合成一次操作。"""
    if flip in ORIENT_MAP:
        return img.transpose(ORIENT_MAP[flip])
    return (img.transpose(Image.FLIP_TOP_BOTTOM)
               .transpose(Image.FLIP_LEFT_RIGHT)
               .transpose(Image.TRANSPOSE))


FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/system/fonts/DroidSansFallback.ttf",
)


def load_font(size):
    for c in FONT_CANDIDATES:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def textlen(d, s, font):
    try:
        return int(d.textlength(s, font=font))
    except Exception:
        b = d.textbbox((0, 0), s, font=font)
        return b[2] - b[0]
