#!/opt/bin/python3
# -*- coding: utf-8 -*-
"""
fbshot.py —— 词典笔截屏：把 /dev/fb0 当前画面保存为 PNG。

用法（词典笔上）:
    python3 fbshot.py                      # 自动命名，存到 /data/screenshots/
    python3 fbshot.py --out /data/screenshots/a.png
    python3 fbshot.py --flip none          # 面板写入用了 --flip none 时
    python3 fbshot.py --raw                # 保存原始竖屏 170x560，不旋转还原

依赖: Pillow（设备上 /opt/bin/python3 已装 12.0.0）
"""

import argparse
import array
import os
import sys
import time

from PIL import Image

FBDEV = "/dev/fb0"
VIRTUAL_SIZE = "/sys/class/graphics/fb0/virtual_size"
BPP_PATH = "/sys/class/graphics/fb0/bits_per_pixel"
DEFAULT_DIR = "/data/screenshots"

# 面板写入时 orient_transpose(img, flip)，这里做逆变换还原成正常阅读方向
INVERSE = {
    "none": Image.TRANSPOSE,
    "h": Image.ROTATE_270,
    "v": Image.ROTATE_90,
    "hv": Image.TRANSVERSE,
}


def make_lut():
    """小端 RGB565 -> RGB 的 65536 项查找表，解码一帧只要一次遍历。"""
    lut = bytearray(65536 * 3)
    for v in range(65536):
        lut[v * 3] = ((v >> 11) & 0x1F) * 255 // 31
        lut[v * 3 + 1] = ((v >> 5) & 0x3F) * 255 // 63
        lut[v * 3 + 2] = (v & 0x1F) * 255 // 31
    return lut


def decode(data, w, h, lut):
    """取第一帧，按小端 RGB565 解码成 RGB 图像。"""
    raw = data[: w * h * 2]
    vals = array.array("H")
    vals.frombytes(raw)
    if sys.byteorder == "big":
        vals.byteswap()
    rgb = bytearray(len(vals) * 3)
    for i, v in enumerate(vals):
        o = i * 3
        p = v * 3
        rgb[o] = lut[p]
        rgb[o + 1] = lut[p + 1]
        rgb[o + 2] = lut[p + 2]
    return Image.frombytes("RGB", (w, h), bytes(rgb))


def read_geometry():
    with open(VIRTUAL_SIZE) as f:
        vx, vy = (int(x) for x in f.read().strip().split(","))
    with open(BPP_PATH) as f:
        bpp = int(f.read().strip())
    if bpp != 16:
        raise RuntimeError(f"仅支持 16bpp，当前 {bpp}bpp")
    xs = vx
    ys = vy // 2 if vy % 2 == 0 else vy  # virtual_size 含双缓冲高度
    return xs, ys


def main():
    ap = argparse.ArgumentParser(description="词典笔截屏 -> PNG")
    ap.add_argument("--flip", default="h", choices=["none", "h", "v", "hv"],
                    help="面板写入时使用的 --flip，用于还原方向（默认 h）")
    ap.add_argument("--out", help="输出文件路径；默认 /data/screenshots/<时间戳>.png")
    ap.add_argument("--dir", default=DEFAULT_DIR, help="截图目录（默认 /data/screenshots）")
    ap.add_argument("--raw", action="store_true", help="保存原始竖屏方向，不做旋转还原")
    args = ap.parse_args()

    try:
        w, h = read_geometry()
    except Exception as e:
        sys.exit(f"读取屏幕参数失败: {e}")

    with open(FBDEV, "rb") as f:
        data = f.read()
    need = w * h * 2
    if len(data) < need:
        sys.exit(f"fb 数据不足: {len(data)} < {need}")

    img = decode(data, w, h, make_lut())
    if not args.raw:
        img = img.transpose(INVERSE[args.flip])

    if args.out:
        path = args.out
    else:
        os.makedirs(args.dir, exist_ok=True)
        path = os.path.join(args.dir, time.strftime("shot_%Y%m%d_%H%M%S.png"))
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    img.save(path)
    print(f"saved {path} ({img.width}x{img.height})")


if __name__ == "__main__":
    main()
