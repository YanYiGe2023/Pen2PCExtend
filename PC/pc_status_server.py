#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pc_status_server.py —— 电脑端：HTTP 暴露状态与当前播放信息，供词典笔轮询。
    /status      电池 + CPU/内存（原端点，保持不变）
    /music       当前播放曲目信息
    /music/cover 封面图片二进制（封面先落盘到 PC 临时目录再提供）

支持 Windows / macOS；音乐读取零第三方依赖（nowplaying-api 仅可选回退）。

用法（电脑上）:
    python pc_status_server.py
    python pc_status_server.py --port 8765
    python pc_status_server.py --music-source none
"""

import argparse
import ctypes
import ctypes.util
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import music_source
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import music_source

SYSTEM = platform.system()


# ---------------------- 通用工具 ----------------------
def _run(argv, timeout=2):
    return subprocess.check_output(
        argv, text=True, stderr=subprocess.DEVNULL, timeout=timeout
    ).strip()


def _unsupported(name):
    return {"percent": None, "error": f"{SYSTEM} 暂不支持读取{name}"}


# ---------------------- 电池 ----------------------
def _battery_win():
    try:
        import ctypes.wintypes

        class SPS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("Reserved1", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.wintypes.DWORD),
                ("BatteryFullLifeTime", ctypes.wintypes.DWORD),
            ]

        st = SPS()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            return {"percent": None, "error": "GetSystemPowerStatus failed"}
    except Exception as e:
        return {"percent": None, "error": f"{type(e).__name__}: {e}"}

    pct = st.BatteryLifePercent
    flag = st.BatteryFlag
    acl = st.ACLineStatus
    out = {
        "percent": None if pct == 255 else int(pct),
        "plugged": None if acl == 255 else bool(acl),
        "charging": bool(flag & 8),
        "no_battery": bool(flag & 128) or pct == 255,
        "low": bool(flag & 2),
        "critical": bool(flag & 4),
    }
    if st.BatteryLifeTime != 0xFFFFFFFF:
        out["seconds_left"] = int(st.BatteryLifeTime)
    return out


def _battery_mac():
    try:
        out = _run(["pmset", "-g", "batt"])
    except Exception as e:
        return {"percent": None, "error": f"{type(e).__name__}: {e}"}

    low = out.lower()
    m = re.search(r"(\d{1,3})%", out)
    percent = min(100, max(0, int(m.group(1)))) if m else None

    no_battery = ("no battery" in low) or ("present: false" in low)
    plugged = None
    if no_battery or "ac power" in low:
        plugged = True
    elif "battery power" in low:
        plugged = False

    charging = False
    if "charging" in low and "discharging" not in low:
        charging = True
        plugged = True
    elif "discharging" in low:
        plugged = False
    elif "charged" in low or "full" in low:
        plugged = True

    data = {
        "percent": percent,
        "plugged": plugged,
        "charging": charging,
        "no_battery": no_battery,
        "low": percent is not None and percent <= 20,
        "critical": percent is not None and percent <= 10,
    }

    if percent is not None and "discharging" in low:
        rem = re.search(r"(\d+):(\d+)\s+remaining", low)
        if rem:
            data["seconds_left"] = int(rem.group(1)) * 60 + int(rem.group(2))
    return data


def get_battery():
    if SYSTEM == "Windows":
        return _battery_win()
    if SYSTEM == "Darwin":
        return _battery_mac()
    return _unsupported("电池状态")


# ---------------------- 内存 ----------------------
def _mem_win():
    try:
        import ctypes.wintypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.wintypes.DWORD),
                ("dwMemoryLoad", ctypes.wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return None
        total = m.ullTotalPhys / (1024.0 ** 3)
        avail = m.ullAvailPhys / (1024.0 ** 3)
        return {
            "percent": int(m.dwMemoryLoad),
            "used_gb": round(total - avail, 1),
            "total_gb": round(total, 1),
        }
    except Exception:
        return None


def _mem_mac():
    try:
        total = int(_run(["sysctl", "-n", "hw.memsize"]))
        page_size = int(_run(["sysctl", "-n", "hw.pagesize"]))
        vm = _run(["vm_stat"])
    except Exception as e:
        return {"percent": None, "error": f"{type(e).__name__}: {e}"}

    def pages(label):
        m = re.search(r"^{}:\s+(\d+)".format(re.escape(label)), vm, re.M)
        return int(m.group(1)) if m else 0

    # free + inactive + speculative 均视为可回收内存
    available = (
        pages("Pages free")
        + pages("Pages inactive")
        + pages("Pages speculative")
    ) * page_size
    used = max(0, total - available)
    pct = round(used * 100.0 / total) if total else None
    return {
        "percent": pct,
        "used_gb": round(used / (1024.0 ** 3), 1),
        "total_gb": round(total / (1024.0 ** 3), 1),
    }


def get_mem():
    if SYSTEM == "Windows":
        return _mem_win()
    if SYSTEM == "Darwin":
        return _mem_mac()
    return _unsupported("内存状态")


# ---------------------- CPU ----------------------
def _cpu_times_win():
    """返回 (idle_ticks, busy_ticks)；Windows KernelTime 包含 IdleTime。"""
    try:
        import ctypes.wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [
                ("dwLowDateTime", ctypes.wintypes.DWORD),
                ("dwHighDateTime", ctypes.wintypes.DWORD),
            ]

        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None

        to_int = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        idle_v, kernel_v, user_v = to_int(idle), to_int(kernel), to_int(user)
        return idle_v, max(0, kernel_v - idle_v) + user_v
    except Exception:
        return None


def _init_libsystem():
    """加载 macOS libSystem，用于读取 Mach 累计 CPU tick。"""
    if SYSTEM != "Darwin":
        return None
    try:
        path = ctypes.util.find_library("System") or "/usr/lib/libSystem.dylib"
        lib = ctypes.CDLL(path)
        lib.mach_host_self.restype = ctypes.c_uint
        lib.host_statistics.argtypes = [
            ctypes.c_uint,                    # host_t
            ctypes.c_int,                     # host_flavor_t
            ctypes.POINTER(ctypes.c_uint),    # host_info_t
            ctypes.POINTER(ctypes.c_uint),    # mach_msg_type_number_t *
        ]
        lib.host_statistics.restype = ctypes.c_int  # kern_return_t
        return lib
    except Exception:
        return None


_LIBSYSTEM = _init_libsystem()
_HOST_CPU_LOAD_INFO = 3  # mach/host_info.h: HOST_CPU_LOAD_INFO
_HOST_CPU_LOAD_INFO_COUNT = 4


def _cpu_times_mac():
    """host_statistics(HOST_CPU_LOAD_INFO) -> (idle, user+system+nice)。"""
    if _LIBSYSTEM is None:
        return None
    try:
        host = _LIBSYSTEM.mach_host_self()
        info = (ctypes.c_uint * _HOST_CPU_LOAD_INFO_COUNT)()
        count = ctypes.c_uint(_HOST_CPU_LOAD_INFO_COUNT)
        ret = _LIBSYSTEM.host_statistics(
            host, _HOST_CPU_LOAD_INFO, info, ctypes.byref(count))
        if ret != 0:
            return None
        user, system, idle, nice = (int(v) for v in info)
        return idle, user + system + nice
    except Exception:
        return None


def _cpu_percent_mac_top():
    """Mach 接口不可用时的兜底：解析 top 的 idle 百分比。"""
    try:
        out = subprocess.check_output(
            ["top", "-l", "2", "-n", "0", "-s", "1"],
            text=True, stderr=subprocess.DEVNULL, timeout=5)
    except Exception:
        return None
    for line in reversed(out.splitlines()):
        if "CPU usage:" not in line:
            continue
        m = re.search(r"([\d.]+)%\s*idle", line, re.I)
        if m:
            try:
                return round(100.0 - float(m.group(1)), 1)
            except ValueError:
                pass
    return None


def _cpu_times_linux():
    try:
        with open("/proc/stat") as f:
            parts = f.readline().split()[1:8]
        vals = [int(x) for x in parts]
        idle = vals[3] + vals[4]
        return idle, sum(vals) - idle
    except Exception:
        return None


_prev_cpu_win = None
_prev_cpu_mac = None
_prev_cpu_linux = None


def _percent_from_times(prev, cur):
    if not prev or not cur:
        return None
    idle_d = max(0, cur[0] - prev[0])
    busy_d = max(0, cur[1] - prev[1])
    total = idle_d + busy_d
    return round(100.0 * busy_d / total, 1) if total > 0 else None


def sample_cpu_percent():
    """每次调用采样一次；首次调用返回 None（没有差值）。"""
    global _prev_cpu_win, _prev_cpu_mac, _prev_cpu_linux

    if SYSTEM == "Windows":
        cur = _cpu_times_win()
        prev, _prev_cpu_win = _prev_cpu_win, cur
        return _percent_from_times(prev, cur)

    if SYSTEM == "Darwin":
        cur = _cpu_times_mac()
        if cur:
            prev, _prev_cpu_mac = _prev_cpu_mac, cur
            value = _percent_from_times(prev, cur)
            if value is not None:
                return value
        return _cpu_percent_mac_top()

    if SYSTEM == "Linux":
        cur = _cpu_times_linux()
        prev, _prev_cpu_linux = _prev_cpu_linux, cur
        return _percent_from_times(prev, cur)

    return None


# ---------------------- 共享状态与 HTTP ----------------------
_stats = {
    "cpu_percent": None,
    "mem_percent": None,
    "mem_used_gb": None,
    "mem_total_gb": None,
}
_stats_lock = threading.Lock()


def _sampler():
    while True:
        time.sleep(1.0)
        try:
            cpu = sample_cpu_percent()
        except Exception:
            cpu = None
        mem = get_mem() or {}
        with _stats_lock:
            _stats["cpu_percent"] = cpu
            _stats["mem_percent"] = mem.get("percent")
            _stats["mem_used_gb"] = mem.get("used_gb")
            _stats["mem_total_gb"] = mem.get("total_gb")


def _empty_music():
    return {
        "playing": False, "state": "stoped", "title": None,
        "artist": None, "album": None, "duration": None, "position": None,
        "playback_rate": None, "source": "none", "app": None, "error": None,
        "cover": {"available": False, "id": None, "mime": None,
                  "width": None, "height": None, "bytes": 0},
        "ts": 0.0,
    }


_music = _empty_music()
_music_lock = threading.Lock()
_cover_dir = None
_cover_file = None
_cover_id = None
_music_config = {
    "source": "auto",
    "lx_url": music_source.LX_DEFAULT_URL,
    "interval": 2.0,
    "nowplaying_timeout": 30.0,
}


def _save_cover(cover):
    """把封面写入 PC 临时目录；仅在封面内容变化时重写。"""
    global _cover_file, _cover_id
    if not cover.get("available") or not cover.get("data"):
        return
    cid = cover.get("id")
    if cid and cid == _cover_id and _cover_file and os.path.exists(_cover_file):
        return
    try:
        os.makedirs(_cover_dir, exist_ok=True)
        ext = ".png" if cover.get("mime") == "image/png" else ".jpg"
        target = os.path.join(_cover_dir, "cover" + ext)
        tmp = target + ".tmp"
        with open(tmp, "wb") as f:
            f.write(cover["data"])
        os.replace(tmp, target)
        for other in (".jpg", ".png"):
            if other != ext:
                try:
                    os.remove(os.path.join(_cover_dir, "cover" + other))
                except OSError:
                    pass
        _cover_file, _cover_id = target, cid
    except Exception as e:
        print(f"[music] 封面保存失败: {e}", file=sys.stderr)


def _music_sampler():
    while True:
        time.sleep(_music_config["interval"])
        try:
            m = music_source.read_music(
                source=_music_config["source"],
                lx_url=_music_config["lx_url"],
                timeout=2.0,
                nowplaying_timeout=_music_config["nowplaying_timeout"])
            m["ts"] = time.time()
            _save_cover(m.get("cover") or {})
            with _music_lock:
                _music.clear()
                _music.update(m)
        except Exception as e:
            with _music_lock:
                _music["error"] = f"{type(e).__name__}: {e}"
                _music["ts"] = time.time()


def music_payload():
    with _music_lock:
        m = dict(_music)
    cover = dict(m.get("cover") or {})
    cover.pop("data", None)  # 二进制走 /music/cover，不塞进 JSON
    if cover.get("available"):
        cover["url"] = "/music/cover"
    m["cover"] = cover
    return m


def payload():
    data = get_battery()
    with _stats_lock:
        data.update(_stats)
    data["platform"] = SYSTEM
    return data


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_cover(self):
        path = _cover_file
        if not path or not os.path.exists(path):
            self.send_error(404)
            return
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            self.send_error(404)
            return
        mime = "image/png" if path.endswith(".png") else "image/jpeg"
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/status":
            self._send_json(payload())
        elif path == "/music":
            self._send_json(music_payload())
        elif path == "/music/cover":
            self._send_cover()
        else:
            self.send_error(404)

    def log_message(self, fmt, *args):
        pass


def main():
    global _cover_dir, _music_config

    ap = argparse.ArgumentParser(
        description="HTTP 暴露电池/CPU/内存与当前播放信息（Windows / macOS）")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--music-source", choices=("auto", "lx", "nowplaying", "none"),
                    default="auto", help="音乐来源，默认 auto（LX Music 优先）")
    ap.add_argument("--lx-url", default=music_source.LX_DEFAULT_URL,
                    help=f"LX Music 开放 API 地址（默认 {music_source.LX_DEFAULT_URL}）")
    ap.add_argument("--music-interval", type=float, default=2.0,
                    help="音乐轮询间隔秒数（默认: 2.0）")
    ap.add_argument("--music-timeout", type=float, default=30.0,
                    help="nowplaying-api 回退读取超时（默认: 30.0）")
    ap.add_argument("--cover-dir", default=None,
                    help="封面临时目录（默认: 系统临时目录/pen2pc_music）")
    args = ap.parse_args()

    _cover_dir = args.cover_dir or os.path.join(tempfile.gettempdir(), "pen2pc_music")
    _music_config = {
        "source": args.music_source,
        "lx_url": args.lx_url,
        "interval": max(0.5, args.music_interval),
        "nowplaying_timeout": args.music_timeout,
    }

    threading.Thread(target=_sampler, daemon=True).start()
    if args.music_source != "none":
        threading.Thread(target=_music_sampler, daemon=True).start()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[pc_status_server] {SYSTEM} "
          f"http://{args.host}:{args.port}/status", file=sys.stderr)
    print(f"  音乐: http://{args.host}:{args.port}/music "
          f"(source={args.music_source})", file=sys.stderr)
    print(f"  封面: http://{args.host}:{args.port}/music/cover "
          f"-> {_cover_dir}", file=sys.stderr)
    print(f"  词典笔: --url http://<本机局域网IP>:{args.port}/status",
          file=sys.stderr)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
