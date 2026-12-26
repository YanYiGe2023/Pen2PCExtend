#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""当前播放信息读取：LX Music 开放 API 优先，nowplaying-api 可选回退。

返回统一结构，供 pc_status_server.py 的 /music 端点使用；mac_now_playing_test.py
也复用本模块，避免两处逻辑分叉。

零第三方依赖：nowplaying-api 只在回退路径需要，未安装时自动跳过。
"""

import base64
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

LX_DEFAULT_URL = "http://127.0.0.1:23330"
LX_FIELDS = ("status,name,singer,albumName,duration,progress,playbackRate,"
             "picUrl,lyricLineText,volume,mute")
LX_STATUS_FIELDS = "status,volume,mute,name,duration,progress"
LX_CONTROL_PATHS = {
    "play": "/play",
    "pause": "/pause",
    "next": "/skip-next",
    "prev": "/skip-prev",
    "seek": "/seek",
    "volume": "/volume",
    "mute": "/mute",
}

try:
    import nowplaying_api as _np
except ImportError:
    _np = None

# 封面按来源标识缓存，避免每次轮询都重新下载同一张图
_ART_CACHE = {}
_ART_CACHE_MAX = 4


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_timestamp(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp()
    except (ValueError, TypeError):
        return None


def _jpeg_size(data):
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seglen = int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6,
                      0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h = int.from_bytes(data[i + 5:i + 7], "big")
            w = int.from_bytes(data[i + 7:i + 9], "big")
            return w, h
        i += 2 + seglen
    return None


def _png_size(data):
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return (int.from_bytes(data[16:20], "big"),
                int.from_bytes(data[20:24], "big"))
    return None


def _image_size(data, mime):
    if mime == "image/png":
        return _png_size(data)
    if mime == "image/jpeg":
        return _jpeg_size(data)
    return _png_size(data) or _jpeg_size(data)


def _guess_mime(data):
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def fetch_artwork(url, timeout=5.0):
    """下载封面，返回 (bytes, mime, (w, h))；失败返回 (b"", None, None)。"""
    if not url:
        return b"", None, None
    cached = _ART_CACHE.get(url)
    if cached is not None:
        return cached

    if url.startswith("data:"):
        head, _, payload = url.partition(",")
        mime = head[5:].split(";")[0] or None
        try:
            data = base64.b64decode(payload) if "base64" in head else payload.encode()
        except Exception:
            data = b""
    else:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Pen2PCExtend/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
                mime = (r.headers.get("Content-Type") or "").split(";")[0] or None
        except Exception:
            return b"", None, None

    mime = mime or _guess_mime(data)
    result = (data, mime, _image_size(data, mime))
    if data:
        _ART_CACHE[url] = result
        if len(_ART_CACHE) > _ART_CACHE_MAX:
            _ART_CACHE.pop(next(iter(_ART_CACHE)))
    return result


def _empty_cover():
    return {
        "available": False,
        "id": None,
        "mime": None,
        "width": None,
        "height": None,
        "bytes": 0,
        "data": b"",
        "url": None,
    }


def _cover_from(data, mime, size, source_url=None):
    cover = _empty_cover()
    if not data:
        return cover
    cover.update({
        "available": True,
        "id": hashlib.sha1(data).hexdigest()[:12],
        "mime": mime,
        "width": size[0] if size else None,
        "height": size[1] if size else None,
        "bytes": len(data),
        "data": data,
        "url": source_url,
    })
    return cover


def read_lx_music(base_url=LX_DEFAULT_URL, timeout=3.0):
    """从 LX Music 开放 API 读取；服务不可用时返回 None。"""
    url = base_url.rstrip("/") + "/status?filter=" + urllib.parse.quote(LX_FIELDS)
    try:
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        return None

    status = data.get("status") or "stoped"
    pic_url = data.get("picUrl") or None
    art, mime, size = fetch_artwork(pic_url, timeout=max(2.0, min(timeout, 5.0)))

    return {
        "ok": status not in ("stoped", "error", ""),
        "playing": status == "playing",
        "state": status,
        "title": data.get("name") or None,
        "artist": data.get("singer") or None,
        "album": data.get("albumName") or None,
        "duration": _to_float(data.get("duration")),
        "position": _to_float(data.get("progress")),
        "playback_rate": _to_float(data.get("playbackRate")),
        "volume": _to_float(data.get("volume")),
        "mute": bool(data["mute"]) if isinstance(data.get("mute"), bool) else None,
        "source": "lx-music",
        "app": "LX Music",
        "cover": _cover_from(art, mime, size, pic_url),
        "error": None,
    }


def lx_status(base_url=LX_DEFAULT_URL, filter_fields=LX_STATUS_FIELDS,
              timeout=2.0):
    """读取 LX Music 开放 API 的原始状态字段；服务不可用时返回 None。"""
    url = (base_url.rstrip("/") + "/status?filter="
           + urllib.parse.quote(filter_fields))
    try:
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def lx_control(action, base_url=LX_DEFAULT_URL, params=None, timeout=2.0):
    """调用 LX Music 开放 API 的播放器控制端点，返回 (ok, detail)。"""
    path = LX_CONTROL_PATHS.get(action)
    if path is None:
        return False, f"不支持的 LX 控制动作: {action}"
    query = urllib.parse.urlencode(params or {})
    url = base_url.rstrip("/") + path + (("?" + query) if query else "")
    try:
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace").strip()
        return True, body or "OK"
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace").strip()
        return False, body or f"HTTP {e.code}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def read_nowplaying_api(timeout=30.0):
    """回退路径：通过 nowplaying-api 读取 macOS 系统媒体中心。"""
    if _np is None:
        return {"ok": False, "playing": False, "state": "error",
                "source": "nowplaying-api", "cover": _empty_cover(),
                "error": "缺少依赖，请执行: pip install nowplaying-api"}
    if sys.platform != "darwin":
        return {"ok": False, "playing": False, "state": "error",
                "source": "nowplaying-api", "cover": _empty_cover(),
                "error": "nowplaying-api 仅支持 macOS"}
    try:
        info = _np.get_info(timeout=timeout)
    except Exception as exc:
        return {"ok": False, "playing": False, "state": "error",
                "source": "nowplaying-api", "cover": _empty_cover(),
                "error": f"读取失败: {exc}"}

    if not info:
        return {"ok": False, "playing": False, "state": "stoped",
                "source": "nowplaying-api", "cover": _empty_cover(),
                "error": "系统媒体中心当前没有正在播放的媒体"}

    rate = _to_float(info.get("playbackRate"))
    duration = _to_float(info.get("duration"))
    elapsed = _to_float(info.get("elapsedTime"))
    ts = _parse_timestamp(info.get("timestamp"))
    position = elapsed
    if rate and rate > 0 and elapsed is not None and ts is not None:
        position = elapsed + max(0.0, time.time() - ts) * rate
    if duration is not None and position is not None:
        position = min(position, duration)

    b64 = info.get("artworkData") or ""
    try:
        art = base64.b64decode(b64) if b64 else b""
    except Exception:
        art = b""
    mime = info.get("artworkMIMEType") or _guess_mime(art)
    size = _image_size(art, mime)

    return {
        "ok": True,
        "playing": bool(rate and rate > 0),
        "state": "playing" if rate and rate > 0 else "paused",
        "title": info.get("title") or None,
        "artist": info.get("artist") or None,
        "album": info.get("album") or None,
        "duration": duration,
        "position": position,
        "playback_rate": rate,
        "volume": None,
        "mute": None,
        "source": "nowplaying-api",
        "app": None,
        "cover": _cover_from(art, mime, size),
        "error": None,
    }


def read_music(source="auto", lx_url=LX_DEFAULT_URL, timeout=3.0,
               nowplaying_timeout=30.0):
    """统一入口。source: auto（默认，LX Music 优先）/ lx / nowplaying / none。"""
    if source == "none":
        return {"ok": False, "playing": False, "state": "stoped",
                "source": "none", "cover": _empty_cover(), "error": None}
    if source in ("auto", "lx"):
        result = read_lx_music(lx_url, timeout=timeout)
        if result is not None:
            return result
        if source == "lx":
            return {"ok": False, "playing": False, "state": "error",
                    "source": "lx-music", "cover": _empty_cover(),
                    "error": f"LX Music API 不可用: {lx_url}/status"}
    return read_nowplaying_api(nowplaying_timeout)
