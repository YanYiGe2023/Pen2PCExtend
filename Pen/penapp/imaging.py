#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pillow 相关工具：方向转置、字体、图标与文本测量。"""

import os
import sys
from functools import lru_cache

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


# 应用目录（pc_status_dash.py 所在目录）及其 fonts/ 子目录里的字体优先，
# 其次才是系统字体；都没有则用 Pillow 默认字体。
APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON_DIR = os.path.join(APP_ROOT, "icons")
FONT_EXTS = (".ttf", ".otf", ".ttc")
LANCZOS = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
SYSTEM_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/system/fonts/DroidSansFallback.ttf",
)


@lru_cache(maxsize=1)
def find_font_files():
    """递归搜索应用目录内的字体文件，返回按优先级排序的元组。"""
    found = []
    fonts_dir = os.path.join(APP_ROOT, "fonts")
    if os.path.isdir(fonts_dir):
        for root, dirs, names in os.walk(fonts_dir):
            dirs.sort()
            for name in sorted(names):
                if name.lower().endswith(FONT_EXTS) and not name.startswith("._"):
                    path = os.path.join(root, name)
                    if os.path.isfile(path):
                        found.append(path)
    try:
        for name in sorted(os.listdir(APP_ROOT)):
            if name.lower().endswith(FONT_EXTS):
                path = os.path.join(APP_ROOT, name)
                if os.path.isfile(path):
                    found.append(path)
    except OSError:
        pass
    return tuple(found)


_reported = set()


def _report(msg):
    if msg not in _reported:
        _reported.add(msg)
        print(f"[font] {msg}", file=sys.stderr)


def load_font(size):
    for path in find_font_files() + SYSTEM_FONT_CANDIDATES:
        try:
            font = ImageFont.truetype(path, size)
        except Exception:
            continue
        _report(f"使用字体: {path}")
        return font
    _report("未找到可用字体，使用 Pillow 默认字体")
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


@lru_cache(maxsize=32)
def load_icon(name, color, height=20):
    """加载 icons/ 下的 LA 单色图标蒙版，按高度缩放并染成 color，返回 RGBA。"""
    path = os.path.join(ICON_DIR, name)
    if not os.path.isfile(path):
        return None
    try:
        with Image.open(path) as src:
            mask = src.convert("LA").getchannel("A")
            w, h = mask.size
            if height and h != height:
                width = max(1, int(round(w * height / float(h))))
                mask = mask.resize((width, height), LANCZOS)
            icon = Image.new("RGBA", mask.size, tuple(color) + (0,))
            icon.putalpha(mask)
            return icon
    except Exception as e:
        _report(f"图标加载失败 {path}: {type(e).__name__}: {e}")
        return None


def textlen(d, s, font):
    try:
        return int(d.textlength(s, font=font))
    except Exception:
        b = d.textbbox((0, 0), s, font=font)
        return b[2] - b[0]
