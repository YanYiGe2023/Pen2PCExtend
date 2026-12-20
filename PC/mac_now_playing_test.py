#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mac_now_playing_test.py -- PC 端独立测试：读取当前播放的歌曲与封面。

复用 music_source.py（LX Music 开放 API 优先，nowplaying-api 可选回退）；
主服务 pc_status_server.py 的 /music 端点用的是同一份逻辑。

用法:
    python3 mac_now_playing_test.py
    python3 mac_now_playing_test.py --json
    python3 mac_now_playing_test.py --repeat 3 --interval 2
    python3 mac_now_playing_test.py --artwork /tmp/cover.jpg
    python3 mac_now_playing_test.py --lx-url http://127.0.0.1:23330
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import music_source as ms


def fmt_time(seconds):
    if seconds is None:
        return "--:--"
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def public_result(result):
    out = {}
    for key, value in result.items():
        if key == "cover":
            out[key] = {k: v for k, v in value.items() if k != "data"}
        else:
            out[key] = value
    return out


def show_human(result):
    if not result.get("ok"):
        print(f"读取失败: {result.get('error') or result.get('state')}")
        return
    art = result.get("cover") or {}
    print(f"来源   : {result.get('source')} / {result.get('app') or '--'}")
    print(f"状态   : {result.get('state')} "
          f"{'(正在播放)' if result.get('playing') else ''}")
    print(f"标题   : {result.get('title') or '--'}")
    print(f"歌手   : {result.get('artist') or '--'}")
    print(f"专辑   : {result.get('album') or '--'}")
    print(f"进度   : {fmt_time(result.get('position'))} / {fmt_time(result.get('duration'))}")
    if art.get("available"):
        print(f"封面   : {art.get('mime')} {int(art.get('width') or 0)}x"
              f"{int(art.get('height') or 0)} {art.get('bytes')} bytes")
    else:
        print("封面   : 无")


def main():
    ap = argparse.ArgumentParser(description="读取当前播放歌曲与封面")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--timeout", type=float, default=30.0,
                    help="nowplaying-api 超时秒数（首次 Swift 预热建议 >= 30）")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--lx-url", default=ms.LX_DEFAULT_URL)
    ap.add_argument("--source", choices=("auto", "lx", "nowplaying", "none"),
                    default="auto")
    ap.add_argument("--artwork", metavar="PATH",
                    help="把封面保存到指定文件或目录（无封面时不写文件）")
    args = ap.parse_args()

    results = []
    for i in range(max(1, args.repeat)):
        if i:
            time.sleep(max(0.0, args.interval))
        result = ms.read_music(source=args.source, lx_url=args.lx_url,
                               timeout=2.0, nowplaying_timeout=args.timeout)
        if args.artwork and (result.get("cover") or {}).get("available"):
            data = result["cover"]["data"]
            path = args.artwork
            if os.path.isdir(path):
                mime = result["cover"].get("mime")
                ext = "png" if mime == "image/png" else "jpg"
                path = os.path.join(path, "cover." + ext)
            try:
                with open(path, "wb") as f:
                    f.write(data)
                result["artwork_file"] = path
            except OSError as e:
                result["artwork_file"] = f"保存失败: {e}"
        results.append(result)

    outputs = [public_result(r) for r in results]
    if args.json:
        print(json.dumps(outputs[0] if len(outputs) == 1 else outputs,
                         ensure_ascii=False, indent=2))
    else:
        for result in results:
            show_human(result)
            if len(results) > 1:
                print("-" * 40)


if __name__ == "__main__":
    main()
