#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""词典笔触摸屏输入（只读 /dev/input/eventN，无第三方依赖）。

参考 PenTouchDemo/touch_reader.py 的实测结论：
    axs15231 / axs_ts 走 MT 协议，ABS_MT_POSITION_X(53)/Y(54)，
    BTN_TOUCH(330) 或 ABS_MT_TRACKING_ID(57) 判定按下/抬起；
    原始坐标与逻辑横屏 560x170 为 1:1（默认 --flip h）。

arm32 Linux 的 struct input_event 为 16 字节 "<IIHHi"。
每次按下只产生一次 click，拖动/长按不会重复触发。
"""

import glob
import os
import select
import struct
import sys

EVENT_FMT = "<IIHHi"
EVENT_SIZE = struct.calcsize(EVENT_FMT)

EV_SYNC, EV_KEY, EV_ABS = 0, 1, 3
BTN_TOUCH = 330
ABS_MT_POSITION_X = 53
ABS_MT_POSITION_Y = 54
ABS_MT_TRACKING_ID = 57


def find_touch_device(preferred=None):
    """从 /proc/bus/input/devices 查找触摸屏 event 节点。"""
    if preferred:
        return preferred if preferred.startswith("/dev/") else "/dev/input/" + preferred
    try:
        with open("/proc/bus/input/devices", "r", encoding="utf-8", errors="replace") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return "/dev/input/event2"

    best = (0, "/dev/input/event2")
    for block in blocks:
        if "B: ABS=" not in block:
            continue
        name, handlers = "", ""
        for line in block.splitlines():
            if line.startswith("N: Name="):
                name = line.split("=", 1)[1].strip().strip('"')
            elif line.startswith("H: Handlers="):
                handlers = line.split("=", 1)[1].strip()
        ev = next((h for h in handlers.split() if h.startswith("event")), None)
        if not ev:
            continue
        low = name.lower()
        score = 0
        if "axs" in low or "ts" in low or "touch" in low:
            score += 10
        if name == "axs_ts":
            score += 20
        if score > best[0]:
            best = (score, "/dev/input/" + ev)
    return best[1]


class TouchReader:
    """非阻塞读取触摸事件，poll() 返回本轮新产生的点击坐标列表。"""

    def __init__(self, device=None, xcode=ABS_MT_POSITION_X,
                 ycode=ABS_MT_POSITION_Y):
        self.path = find_touch_device(device)
        self.xcode, self.ycode = xcode, ycode
        self.fd = None
        self._buf = b""
        self._x = self._y = None
        self._pressed = False
        self._reported_down = False
        try:
            self.fd = os.open(self.path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as e:
            print(f"[touch] 无法打开 {self.path}: {e}（触摸控制不可用）",
                  file=sys.stderr)

    @property
    def available(self):
        return self.fd is not None

    def _on_event(self, evt_type, code, value, clicks):
        if evt_type == EV_ABS:
            if code == self.xcode:
                self._x = value
            elif code == self.ycode:
                self._y = value
            elif code == ABS_MT_TRACKING_ID:
                self._pressed = value >= 0
        elif evt_type == EV_KEY and code == BTN_TOUCH:
            self._pressed = value == 1
        elif evt_type == EV_SYNC and code == 0:
            if self._pressed and not self._reported_down:
                if self._x is not None and self._y is not None:
                    clicks.append((self._x, self._y))
                self._reported_down = True
            elif not self._pressed:
                self._reported_down = False

    def poll(self, timeout=0.0):
        """读取可用事件并返回 [(x, y), ...]；设备不可用时返回空列表。"""
        if self.fd is None:
            return []
        clicks = []
        try:
            r, _, _ = select.select([self.fd], [], [], timeout)
        except (OSError, ValueError):
            return clicks
        if not r:
            return clicks
        try:
            chunk = os.read(self.fd, EVENT_SIZE * 64)
        except BlockingIOError:
            chunk = b""
        except OSError:
            self.close()
            return clicks
        self._buf += chunk
        while len(self._buf) >= EVENT_SIZE:
            _, _, evt_type, code, value = struct.unpack_from(EVENT_FMT, self._buf)
            self._on_event(evt_type, code, value, clicks)
            self._buf = self._buf[EVENT_SIZE:]
        return clicks

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
