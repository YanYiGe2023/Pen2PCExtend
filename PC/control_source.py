#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""电脑端音量与播放器控制后端（零第三方依赖）。

默认走 LX Music 开放 API（与 music_source.py 共用地址），保证读取源与
控制目标一致；不可用时回退系统媒体控制与系统输出音量（macOS: nowplaying-api
的 MediaRemote 命令 + AppleScript 音量；Windows: PowerShell 媒体键）。

可显式指定 target="system" 控制系统媒体中心（Apple Music 等）或
target="player" 仅控制 LX Music。
"""

import platform
import re
import subprocess

import music_source

try:
    import nowplaying_api as _np
except ImportError:
    _np = None

SYSTEM = platform.system()

_NP_COMMANDS = {
    "play": "play",
    "pause": "pause",
    "toggle": "togglePlayPause",
    "next": "next",
    "prev": "previous",
}

ACTIONS = (
    "volume_up", "volume_down", "set_volume", "mute", "unmute", "toggle_mute",
    "play", "pause", "toggle", "next", "prev", "seek",
)

ACTION_ALIASES = {
    "volume_up": "volume_up", "vol_up": "volume_up", "volume+": "volume_up",
    "volume_down": "volume_down", "vol_down": "volume_down", "volume-": "volume_down",
    "set_volume": "set_volume", "volume": "set_volume",
    "mute": "mute", "unmute": "unmute", "toggle_mute": "toggle_mute",
    "play": "play", "pause": "pause",
    "toggle": "toggle", "play_pause": "toggle", "toggle_play": "toggle",
    "next": "next", "next_track": "next", "skip_next": "next",
    "prev": "prev", "previous": "prev", "prev_track": "prev", "skip_prev": "prev",
    "seek": "seek",
}

_VOLUME_ACTIONS = frozenset((
    "volume_up", "volume_down", "set_volume", "mute", "unmute", "toggle_mute",
))


def canonical_action(action):
    if action is None:
        return None
    return ACTION_ALIASES.get(str(action).strip().lower().replace("-", "_"))


def normalize_target(target):
    value = str(target or "auto").strip().lower().replace("-", "_")
    if value in ("player", "lx", "lx_music", "app"):
        return "player"
    if value in ("system", "os", "mac", "windows"):
        return "system"
    return "auto"


def _run(argv, timeout=3.0, input_text=None):
    return subprocess.check_output(
        argv, input=input_text, text=True,
        stderr=subprocess.PIPE, timeout=timeout).strip()


def _clamp(value, lo=0, hi=100):
    return max(lo, min(hi, int(round(value))))


# ---------------------- 音量读取 ----------------------
def _mac_system_volume():
    out = _run(["osascript", "-e", "get volume settings"])
    m = re.search(r"output volume:(\d+)", out)
    mute = re.search(r"output muted:(true|false)", out, re.I)
    return {
        "percent": int(m.group(1)) if m else None,
        "mute": mute.group(1).lower() == "true" if mute else None,
    }


def get_volume(target="auto", lx_url=music_source.LX_DEFAULT_URL, timeout=2.0):
    """返回 {"target", "percent", "mute", "backend", "error"}。"""
    target = normalize_target(target)
    out = {"target": target, "percent": None, "mute": None,
           "backend": None, "error": None}
    if target == "player":
        st = music_source.lx_status(lx_url, "volume,mute", timeout=timeout)
        if st is None:
            out["error"] = f"LX Music API 不可用: {lx_url}/status"
            return out
        vol = st.get("volume")
        out["percent"] = _clamp(vol) if vol is not None else None
        out["mute"] = bool(st["mute"]) if isinstance(st.get("mute"), bool) else None
        out["backend"] = "lx-music"
        return out
    if SYSTEM == "Darwin":
        try:
            out.update(_mac_system_volume())
            out["backend"] = "macos-applescript"
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"
    elif target == "system":
        out["error"] = "当前系统暂不支持读取系统音量（可指定 target=player 控制 LX Music 音量）"
    else:
        st = music_source.lx_status(lx_url, "volume,mute", timeout=timeout)
        if st is not None:
            vol = st.get("volume")
            out.update({
                "percent": _clamp(vol) if vol is not None else None,
                "mute": bool(st["mute"]) if isinstance(st.get("mute"), bool) else None,
                "backend": "lx-music",
            })
        else:
            out["error"] = "系统音量与 LX Music 音量均不可读"
    return out


# ---------------------- 音量控制 ----------------------
def _apply_player_volume(action, step, volume, mute, lx_url, timeout):
    st = music_source.lx_status(lx_url, "status,volume,mute", timeout=timeout)
    if st is None:
        return False, "lx-music", f"LX Music API 不可用: {lx_url}/status"

    if action in ("volume_up", "volume_down", "set_volume"):
        current = _clamp(st["volume"]) if st.get("volume") is not None else None
        if action == "set_volume":
            new = _clamp(volume)
        elif current is None:
            return False, "lx-music", "无法读取 LX Music 当前音量，请直接指定 volume"
        else:
            new = _clamp(current + (step if action == "volume_up" else -step))
        ok, detail = music_source.lx_control(
            "volume", lx_url, {"volume": new}, timeout=timeout)
        if not ok:
            return False, "lx-music", detail
        extra = ""
        if mute is not None:
            ok2, detail2 = music_source.lx_control(
                "mute", lx_url, {"mute": "true" if mute else "false"}, timeout=timeout)
            extra = f", 静音: {bool(mute)}" if ok2 else f", 静音失败: {detail2}"
        return True, "lx-music", f"播放器音量 {current} -> {new}%{extra}"

    if action == "toggle_mute":
        new_mute = not bool(st.get("mute"))
    else:
        new_mute = action == "mute"
    ok, detail = music_source.lx_control(
        "mute", lx_url, {"mute": "true" if new_mute else "false"}, timeout=timeout)
    return (True, "lx-music", f"播放器静音: {new_mute}") if ok else (False, "lx-music", detail)


def _apply_system_volume(action, step, volume, mute):
    if SYSTEM == "Windows":
        if action == "volume_up":
            key, times = "{VOLUME_UP}", max(1, int(round(step / 2)))
        elif action == "volume_down":
            key, times = "{VOLUME_DOWN}", max(1, int(round(step / 2)))
        elif action == "toggle_mute":
            key, times = "{VOLUME_MUTE}", 1
        else:
            return False, "windows-sendkeys", (
                "Windows 系统音量仅支持 volume_up / volume_down / toggle_mute"
                "（精确设值请用 target=player）")
        ps = ("Add-Type -AssemblyName System.Windows.Forms; "
              + "; ".join(f'[System.Windows.Forms.SendKeys]::SendWait("{key}")'
                          for _ in range(times)))
        try:
            _run(["powershell", "-NoProfile", "-Command", ps], timeout=5.0)
            return True, "windows-sendkeys", f"发送 {key} x{times}"
        except Exception as e:
            return False, "windows-sendkeys", f"{type(e).__name__}: {e}"

    if SYSTEM != "Darwin":
        return False, "unsupported", f"{SYSTEM} 暂不支持系统音量控制"

    try:
        cur = _mac_system_volume()
    except Exception as e:
        return False, "macos-applescript", f"{type(e).__name__}: {e}"

    if action in ("volume_up", "volume_down", "set_volume"):
        current = cur["percent"]
        if action == "set_volume":
            new = _clamp(volume)
        elif current is None:
            return False, "macos-applescript", "无法读取系统音量"
        else:
            new = _clamp(current + (step if action == "volume_up" else -step))
        _run(["osascript", "-e", f"set volume output volume {new}"])
        detail = f"系统音量 {current} -> {new}%"
        if mute is not None:
            _run(["osascript", "-e",
                  f"set volume output muted {'true' if mute else 'false'}"])
            detail += f", 静音: {bool(mute)}"
        return True, "macos-applescript", detail

    if action == "toggle_mute":
        new_mute = not bool(cur["mute"])
    else:
        new_mute = action == "mute"
    _run(["osascript", "-e",
          f"set volume output muted {'true' if new_mute else 'false'}"])
    return True, "macos-applescript", f"系统静音: {new_mute}"


# ---------------------- 媒体控制兜底 ----------------------
def _nowplaying_media(action):
    """macOS MediaRemote 控制（nowplaying-api，ctypes 直调，无需 Swift 预热）。

    返回 (ok, backend, detail)；不可用时返回 None 交给下一层兜底。
    """
    if _np is None or SYSTEM != "Darwin":
        return None
    cmd = _NP_COMMANDS.get(action)
    if cmd is None:
        return None
    try:
        ok = bool(_np.send_command(cmd))
    except Exception as e:
        return False, "nowplaying-api", (
            f"send_command({cmd}) 失败: {type(e).__name__}: {e}")
    return ((True, "nowplaying-api", f"MediaRemote: {cmd}") if ok else
            (False, "nowplaying-api", f"MediaRemote 拒绝命令: {cmd}"))


def _media_key_fallback(action):
    """LX Music 开放 API 不可用时的系统级兜底，返回 (ok, backend, detail)。"""
    if SYSTEM == "Darwin":
        res = _nowplaying_media(action)
        if res and res[0]:
            return res
        prefix = f"{res[2]}；" if res else ""
    else:
        prefix = ""

    if SYSTEM == "Windows":
        key = {"toggle": "{MEDIA_PLAY_PAUSE}", "play": "{MEDIA_PLAY_PAUSE}",
               "pause": "{MEDIA_PLAY_PAUSE}", "next": "{MEDIA_NEXT_TRACK}",
               "prev": "{MEDIA_PREV_TRACK}"}.get(action)
        if key is None:
            return False, "windows-sendkeys", "媒体键不支持该动作"
        try:
            _run(["powershell", "-NoProfile", "-Command",
                  'Add-Type -AssemblyName System.Windows.Forms; '
                  f'[System.Windows.Forms.SendKeys]::SendWait("{key}")'], timeout=5.0)
            return True, "windows-sendkeys", f"发送 {key}"
        except Exception as e:
            return False, "windows-sendkeys", f"{type(e).__name__}: {e}"

    if SYSTEM == "Darwin":
        script = {"toggle": "playpause", "play": "play", "pause": "pause",
                  "next": "next track", "prev": "previous track"}.get(action)
        if script is None:
            return False, "macos-applescript", prefix + "AppleScript 兜底不支持该动作"
        for app in ("Music", "Spotify"):
            try:
                subprocess.check_output(["pgrep", "-x", app], stderr=subprocess.DEVNULL)
            except Exception:
                continue
            try:
                _run(["osascript", "-e",
                      f'tell application "{app}" to {script}'], timeout=3.0)
                return True, "macos-applescript", prefix + f"{app}: {script}"
            except Exception as e:
                return False, "macos-applescript", (
                    prefix + f"{app} 控制失败: {type(e).__name__}: {e}")
        return False, "macos-applescript", (
            prefix + "LX Music 开放 API 不可用，且未发现运行中的 Music / Spotify")

    return False, "unsupported", f"{SYSTEM} 暂不支持媒体键回退"


# ---------------------- 统一入口 ----------------------
def apply(action, *, step=5, volume=None, mute=None, offset=None, delta=False,
          target="auto", lx_url=music_source.LX_DEFAULT_URL, timeout=2.0):
    """执行控制动作，返回 (ok, backend, detail)。"""
    canonical = canonical_action(action)
    if canonical is None:
        return False, "none", f"不支持的 action: {action}"
    tgt = normalize_target(target)
    step = _clamp(step, 1, 100)
    if canonical == "set_volume" and volume is None:
        return False, "none", "set_volume 需要 volume 参数（0-100）"

    if canonical in _VOLUME_ACTIONS:
        if tgt == "player":
            return _apply_player_volume(canonical, step, volume, mute, lx_url, timeout)
        ok, backend, detail = _apply_system_volume(canonical, step, volume, mute)
        if ok or tgt == "system":
            return ok, backend, detail
        ok2, backend2, detail2 = _apply_player_volume(
            canonical, step, volume, mute, lx_url, timeout)
        if ok2:
            return True, backend2, f"系统音量不可用，已改用播放器音量；{detail2}"
        return False, backend, f"{detail}；回退播放器音量失败: {detail2}"

    if canonical == "seek":
        if offset is None:
            return False, "none", "seek 需要 offset 参数（秒）"
        target_offset = float(offset)
        st = None if tgt == "system" else music_source.lx_status(
            lx_url, "progress,duration", timeout=timeout)
        if delta:
            if st is not None:
                target_offset = float(st.get("progress") or 0.0) + target_offset
                if st.get("duration") is not None:
                    target_offset = min(target_offset, float(st["duration"]))
            elif _np is not None and SYSTEM == "Darwin":
                try:
                    info = _np.get_info(timeout=max(3.0, timeout))
                    elapsed = float((info or {}).get("elapsedTime") or 0.0)
                    target_offset = elapsed + target_offset
                    duration = float((info or {}).get("duration") or 0.0)
                    if duration > 0:
                        target_offset = min(target_offset, duration)
                except Exception as e:
                    return False, "nowplaying-api", (
                        f"无法读取当前进度以计算相对 seek: {type(e).__name__}: {e}")
            else:
                return False, "lx-music", "无法读取当前进度以计算相对 seek"
        target_offset = max(0.0, target_offset)
        if st is not None:
            ok, detail = music_source.lx_control(
                "seek", lx_url, {"offset": target_offset}, timeout=timeout)
            return ok, "lx-music", detail
        if _np is not None and SYSTEM == "Darwin":
            try:
                _np.seek(target_offset)
                return True, "nowplaying-api", f"MediaRemote: seek {target_offset:.1f}s"
            except Exception as e:
                return False, "nowplaying-api", f"seek 失败: {type(e).__name__}: {e}"
        return False, "lx-music", f"LX Music API 不可用: {lx_url}/status"

    if tgt == "system":
        return _media_key_fallback("toggle" if canonical == "toggle" else canonical)

    if canonical == "toggle":
        st = music_source.lx_status(lx_url, "status", timeout=timeout)
        if st is None:
            if tgt == "player":
                return False, "lx-music", f"LX Music API 不可用: {lx_url}/status"
            return _media_key_fallback("toggle")
        canonical = "pause" if st.get("status") == "playing" else "play"

    ok, detail = music_source.lx_control(canonical, lx_url, timeout=timeout)
    if ok:
        return True, "lx-music", detail
    if tgt == "player":
        return False, "lx-music", detail
    ok2, backend, detail2 = _media_key_fallback(canonical)
    if ok2:
        return True, backend, f"LX 控制失败({detail})，已回退系统媒体键；{detail2}"
    return False, "lx-music", f"LX 控制失败: {detail}；媒体键回退: {detail2}"
