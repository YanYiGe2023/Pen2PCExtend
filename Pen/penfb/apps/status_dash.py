#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""词典笔常驻显示：有音乐播放时显示曲目面板，否则显示电池/CPU/内存三栏。"""

import argparse
import sys
import time

from .. import fbdev, imaging, rgb565
from ..dashboard import render
from ..music import MusicPoller, music_url_from
from ..music_dash import COVER_SIZE, render as render_music
from ..status import Poller


def _brightness_arg(text):
    try:
        return fbdev.parse_brightness(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


def main():
    ap = argparse.ArgumentParser(description="词典笔常驻显示电脑状态 / 当前播放")
    ap.add_argument("--url", default="http://192.168.1.100:8765/status")
    ap.add_argument("--music-url", default=None,
                    help="音乐端点（默认由 --url 推导为 /music）")
    ap.add_argument("--music-interval", type=float, default=2.0,
                    help="音乐轮询间隔秒数（默认: 2.0）")
    ap.add_argument("--no-music", action="store_true", help="禁用音乐面板")
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--fps", type=float, default=10.0)
    ap.add_argument("--flip", default="h", choices=["none", "h", "v", "hv"])
    ap.add_argument("--keepawake", action=argparse.BooleanOptionalAction,
                    default=True, help="防熄屏（默认开启；--no-keepawake 关闭）")
    ap.add_argument("--keepawake-interval", type=float, default=0.5,
                    help="防熄屏操作间隔秒数（默认: 0.5，原厂每 15 秒会熄屏）")
    ap.add_argument("--brightness", type=_brightness_arg, default=("max", None),
                    help="亮度策略: max(默认,拉满) / keep(不修改) / 整数原始值 / 50%% 百分比")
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
    music_url = args.music_url or music_url_from(args.url)
    print(f'[dash] fb {xs}x{ys}@{geo["bpp"]}bpp logical={W}x{H} '
          f'conv={conv_name} url={args.url} music={music_url} '
          f'brightness={args.brightness} keepawake={args.keepawake} '
          f'keepawake_interval={args.keepawake_interval}', file=sys.stderr)

    fonts = {
        "big": imaging.load_font(42),
        "small": imaging.load_font(14),
        "music_title": imaging.load_font(24),
        "music_artist": imaging.load_font(16),
        "music_small": imaging.load_font(13),
        "music_tiny": imaging.load_font(12),
    }
    poller = Poller(args.url, interval=args.interval)
    poller.start()
    music_poller = None
    if not args.no_music:
        music_poller = MusicPoller(music_url, interval=args.music_interval,
                                   cover_size=COVER_SIZE)
        music_poller.start()

    # 启动时先保活一次，避免渲染首帧前系统息屏
    if args.keepawake:
        fbdev.keep_awake(args.keepawake_interval, args.brightness)

    dt = 1.0 / max(1.0, args.fps)
    try:
        while True:
            t0 = time.perf_counter()
            stats = poller.snapshot()
            music, cover = (music_poller.snapshot() if music_poller else (None, None))
            if music and music.get("playing"):
                img = render_music(W, H, music, stats, fonts, cover, time.time())
            else:
                img = render(W, H, stats, fonts)
            fb.show(conv(imaging.orient_transpose(img, args.flip)))
            if args.keepawake:
                fbdev.keep_awake(args.keepawake_interval, args.brightness)
            s = dt - (time.perf_counter() - t0)
            if s > 0:
                time.sleep(s)
    except KeyboardInterrupt:
        pass
    finally:
        fbdev.release_no_suspend()
        poller.stop()
        if music_poller:
            music_poller.stop()
        fb.close()
