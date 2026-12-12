#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""词典笔常驻显示电脑电池 / CPU / 内存。"""

import argparse
import sys
import time

from .. import fbdev, imaging, rgb565
from ..dashboard import render
from ..status import Poller


def main():
    ap = argparse.ArgumentParser(description="词典笔常驻显示电脑电池/CPU/内存")
    ap.add_argument("--url", default="http://192.168.1.100:8765/status")
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--fps", type=float, default=10.0)
    ap.add_argument("--flip", default="h", choices=["none", "h", "v", "hv"])
    ap.add_argument("--no-keepawake", action="store_true")
    args = ap.parse_args()

    if fbdev.fcntl is None:
        sys.exit("需要 fcntl（Linux）")
    try:
        geo = fbdev.read_geometry()
    except Exception as e:
        sys.exit(f"无法读取 {fbdev.FBDEV}: {e}")

    xs, ys = geo["xs"], geo["ys"]
    W, H = ys, xs
    conv_name, conv = rgb565.get_converter()
    fb = fbdev.FB(geo, tile=True, vsync=False)
    print(f'[dash] fb {xs}x{ys}@{geo["bpp"]}bpp logical={W}x{H} '
          f'conv={conv_name} url={args.url}', file=sys.stderr)

    fonts = {"big": imaging.load_font(42), "small": imaging.load_font(14)}
    poller = Poller(args.url, interval=args.interval)
    poller.start()

    dt = 1.0 / max(1.0, args.fps)
    try:
        while True:
            t0 = time.perf_counter()
            img = render(W, H, poller.snapshot(), fonts)
            fb.show(conv(imaging.orient_transpose(img, args.flip)))
            if not args.no_keepawake:
                fbdev.keep_awake()
            s = dt - (time.perf_counter() - t0)
            if s > 0:
                time.sleep(s)
    except KeyboardInterrupt:
        pass
    finally:
        poller.stop()
        fb.close()
