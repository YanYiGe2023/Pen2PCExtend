#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Linux framebuffer 访问层：ioctl 读取几何、mmap 上屏、防熄屏。"""

import glob
import mmap
import os
import struct
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:
    fcntl = None

FBDEV = "/dev/fb0"
FBIOGET_VSCREENINFO = 0x4600
FBIOGET_FSCREENINFO = 0x4602
FBIOPAN_DISPLAY = 0x4606
FBIO_WAITFORVSYNC = 0x4608


def read_geometry():
    """从 /dev/fb0 读取分辨率、bpp、显存大小与行跨度。"""
    fd = os.open(FBDEV, os.O_RDWR)
    try:
        vb = bytearray(256)
        fcntl.ioctl(fd, FBIOGET_VSCREENINFO, vb)
        xs = struct.unpack_from("<I", vb, 0)[0]
        ys = struct.unpack_from("<I", vb, 4)[0]
        xsv = struct.unpack_from("<I", vb, 8)[0]
        ysv = struct.unpack_from("<I", vb, 12)[0]
        bpp = struct.unpack_from("<I", vb, 24)[0]

        fb = bytearray(256)
        fcntl.ioctl(fd, FBIOGET_FSCREENINFO, fb)
        smem = struct.unpack_from("<I", fb, 20)[0]
        line = struct.unpack_from("<I", fb, 44)[0]
        if bpp in (8, 15, 16, 24, 32) and xs > 0:
            expect = xs * (bpp // 8)
            if line != expect:
                smem2 = struct.unpack_from("<I", fb, 24)[0]
                line2 = struct.unpack_from("<I", fb, 48)[0]
                if line2 == expect:
                    smem, line = smem2, line2
    finally:
        os.close(fd)

    if line == 0:
        line = xs * (bpp // 8)
    if xsv == 0:
        xsv = xs
    if ysv == 0:
        ysv = ys
    if smem == 0:
        smem = xsv * ysv * bpp // 8
    return dict(xs=xs, ys=ys, xsv=xsv, ysv=ysv, bpp=bpp, line=line, smem=smem)


class FB:
    """mmap framebuffer，支持多页 tiling 与 pan display。"""

    def __init__(self, geo, tile=True, vsync=False):
        self.geo = geo
        self.tile = tile
        self.vsync = vsync
        self.fd = os.open(FBDEV, os.O_RDWR)
        self.mm = mmap.mmap(self.fd, geo["smem"])
        self.frame_size = geo["xs"] * geo["ys"] * geo["bpp"] // 8
        self.pages = max(1, geo["smem"] // max(1, self.frame_size))
        self._vsync_ok = None

    def show(self, buf):
        n = len(buf)
        self.mm[0:n] = buf
        if self.tile:
            off, smem = n, len(self.mm)
            while off + n <= smem:
                self.mm[off:off + n] = buf
                off += n

        vb = bytearray(256)
        fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, vb)
        struct.pack_into("<I", vb, 20, 0)
        fcntl.ioctl(self.fd, FBIOPAN_DISPLAY, vb)

        if self.vsync and self._vsync_ok is not False:
            try:
                fcntl.ioctl(self.fd, FBIO_WAITFORVSYNC, bytearray(4))
                self._vsync_ok = True
            except OSError:
                self._vsync_ok = False

    def close(self):
        try:
            self.mm.close()
        except Exception:
            pass
        try:
            os.close(self.fd)
        except Exception:
            pass


_last_awake = [0.0]


def parse_brightness(text):
    """解析亮度参数，返回 (mode, arg)。

    max / full        -> ("max", None)     拉到 max_brightness（默认）
    keep / none / off -> ("keep", None)    完全不修改亮度
    整数              -> ("raw", n)        直接写入原始值，超过上限时取上限
    NN%               -> ("percent", x)   按 max_brightness 的百分比写入
    """
    v = str(text).strip().lower()
    if v in ("keep", "none", "off", "no"):
        return ("keep", None)
    if v in ("max", "full"):
        return ("max", None)
    if v.endswith("%"):
        try:
            pct = float(v[:-1])
        except ValueError:
            raise ValueError(f"无效的亮度百分比: {text}")
        if not 0 <= pct <= 100:
            raise ValueError("亮度百分比需在 0~100 之间")
        return ("percent", pct)
    try:
        n = int(v, 0)
    except ValueError:
        raise ValueError(f"无效的亮度值: {text}")
    if n < 0:
        raise ValueError("亮度原始值不能为负")
    return ("raw", n)


POWER_STATE = "/sys/power/state"
NO_SUSPEND_FILE = "/tmp/no_suspend"
_we_bound = [False]
_suspend_logged = [False]


def _power_state():
    try:
        with open(POWER_STATE) as f:
            return f.read().strip()
    except Exception:
        return ""


def ensure_no_suspend():
    """盖住 /sys/power/state，阻止原厂程序写 mem 让设备深度休眠。

    设备自带 penweb 也是这么做的：原厂 guliteos_test 会往 /sys/power/state
    写 mem 挂起整机，且没有 wake_lock / autosleep 节点，只能用 bind mount
    把这个节点盖成占位文件。已被别的进程盖住时不动，退出时也不解绑。
    """
    cur = _power_state()
    if cur == "blocked":
        return True
    if "mem" not in cur:
        return False
    try:
        with open(NO_SUSPEND_FILE, "w") as f:
            f.write("blocked")
        rc = subprocess.call(
            ["mount", "--bind", NO_SUSPEND_FILE, POWER_STATE],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        return False
    if rc == 0 and _power_state() == "blocked":
        _we_bound[0] = True
        if not _suspend_logged[0]:
            _suspend_logged[0] = True
            print("[fbdev] 已阻止深度休眠 (/sys/power/state bind mount)",
                  file=sys.stderr)
        return True
    return False


def release_no_suspend():
    """仅在自己绑定过时才解绑，恢复设备原厂休眠行为。"""
    if _we_bound[0] and _power_state() == "blocked":
        try:
            subprocess.call(
                ["umount", POWER_STATE],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        finally:
            _we_bound[0] = False


def keep_awake(interval=2.0, brightness=None):
    """周期性把屏幕 blank 拉回 0，并按策略设置背光亮度，防止词典笔熄屏。

    同时反复确认 /sys/power/state 被盖住，避免原厂 3 分钟深度休眠把整机挂起。
    interval: 两次操作之间的最小间隔（秒）
    brightness: parse_brightness() 返回的 (mode, arg)；None 等价于不修改亮度
    """
    now = time.time()
    if now - _last_awake[0] < interval:
        return
    _last_awake[0] = now

    ensure_no_suspend()

    try:
        with open("/sys/class/graphics/fb0/blank", "w") as f:
            f.write("0")
    except Exception:
        pass

    mode, arg = brightness if brightness is not None else ("keep", None)
    if mode == "keep":
        return

    for p in glob.glob("/sys/class/backlight/*/brightness"):
        try:
            with open(os.path.join(os.path.dirname(p), "max_brightness")) as f:
                mx = int(f.read().strip())
            if mode == "max":
                val = mx
            elif mode == "raw":
                val = min(arg, mx)
            else:  # percent
                val = int(round(mx * arg / 100.0))
            val = max(0, min(mx, val))
            with open(p, "w") as f:
                f.write(str(val))
        except Exception:
            pass
