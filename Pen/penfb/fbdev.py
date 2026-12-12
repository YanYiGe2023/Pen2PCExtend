#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Linux framebuffer 访问层：ioctl 读取几何、mmap 上屏、防熄屏。"""

import glob
import mmap
import os
import struct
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


def keep_awake():
    """周期性把屏幕 blank 与背光亮度拉回，防止词典笔熄屏。"""
    now = time.time()
    if now - _last_awake[0] < 2.0:
        return
    _last_awake[0] = now

    try:
        with open("/sys/class/graphics/fb0/blank", "w") as f:
            f.write("0")
    except Exception:
        pass

    for p in glob.glob("/sys/class/backlight/*/brightness"):
        try:
            with open(os.path.join(os.path.dirname(p), "max_brightness")) as f:
                mx = int(f.read().strip())
            with open(p, "w") as f:
                f.write(str(mx))
        except Exception:
            pass
