#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pc_status_server.py —— 电脑端：HTTP 暴露电池 + CPU/内存状态，供词典笔轮询。
支持 Windows / macOS，零第三方依赖。

用法（电脑上）:
    python pc_status_server.py
    python pc_status_server.py --port 8765
"""

import argparse
import ctypes
import ctypes.util
import json
import platform
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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


def payload():
    data = get_battery()
    with _stats_lock:
        data.update(_stats)
    data["platform"] = SYSTEM
    return data


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?", 1)[0] != "/status":
            self.send_error(404)
            return
        body = json.dumps(payload(), ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


def main():
    ap = argparse.ArgumentParser(
        description="HTTP 暴露电池 + CPU/内存状态（Windows / macOS）")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()

    threading.Thread(target=_sampler, daemon=True).start()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[pc_status_server] {SYSTEM} "
          f"http://{args.host}:{args.port}/status", file=sys.stderr)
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
