#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后台轮询电脑 /music 与 /music/cover，封面只在新歌时拉取并缓存于内存。"""

import io
import json
import sys
import threading
import time
import urllib.parse
import urllib.request

from PIL import Image


def empty_state():
    return {
        "playing": False,
        "state": "stoped",
        "title": None,
        "artist": None,
        "album": None,
        "duration": None,
        "position": None,
        "playback_rate": None,
        "source": "none",
        "app": None,
        "error": None,
        "cover": {"available": False, "id": None, "mime": None,
                  "width": None, "height": None, "bytes": 0},
        "ts": 0.0,
        "local_ts": 0.0,
    }


def music_url_from(status_url):
    """由 /status 地址推导 /music 地址。"""
    url = status_url.strip()
    if url.endswith("/status"):
        return url[:-len("/status")] + "/music"
    if url.endswith("/"):
        return url + "music"
    return url + "/music"


def cover_url_from(music_url):
    """由 /music 地址推导 /music/cover 地址。"""
    parts = urllib.parse.urlsplit(music_url)
    path = parts.path.rstrip("/")
    if path.endswith("/music"):
        path = path[:-len("/music")] + "/music/cover"
    else:
        path = path + "/music/cover"
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, path, "", ""))


def config_url_from(music_url):
    """由 /music 地址推导 /pen/config 地址。"""
    parts = urllib.parse.urlsplit(music_url)
    path = parts.path.rstrip("/")
    if path.endswith("/music"):
        path = path[:-len("/music")] + "/pen/config"
    else:
        path = path + "/pen/config"
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, path, "", ""))


def _square_cover(img, size):
    """中心裁正方形 + LANCZOS 缩放；仅用于 PC 未做缩放时的兜底。"""
    w, h = img.size
    if w == h == size:
        return img
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    crop = img.crop((left, top, left + side, top + side))
    try:
        resample = Image.Resampling.LANCZOS
    except AttributeError:
        resample = Image.LANCZOS
    return crop.resize((size, size), resample)


class MusicPoller(threading.Thread):
    """后台轮询音乐状态；主循环只读缓存，不阻塞渲染。

    cover_size: 封面的实际显示分辨率（正方形边长）。连接成功后上报给 PC，
                PC 直接下发点对点封面，避免 Pen 端每帧做 LANCZOS 缩放。
    """

    def __init__(self, url, interval=2.0, timeout=1.5, cover_timeout=3.0,
                 cover_size=None):
        super().__init__(daemon=True)
        self.url = url
        self.cover_url = cover_url_from(url)
        self.config_url = config_url_from(url)
        self.cover_size = cover_size
        self.interval = interval
        self.timeout = timeout
        self.cover_timeout = cover_timeout
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self.state = empty_state()
        self._cover = None
        self._cover_id = None
        self._config_reported = False
        self._config_unsupported = False

    def _report_config(self):
        if self._config_reported or self._config_unsupported or not self.cover_size:
            return
        try:
            body = json.dumps({"cover_size": int(self.cover_size)}).encode("utf-8")
            req = urllib.request.Request(
                self.config_url, data=body, method="POST",
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                r.read()
            self._config_reported = True
            print(f'[music] 已上报 Pen 配置: cover_size={self.cover_size}',
                  file=sys.stderr)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                self._config_unsupported = True  # 旧版 PC 服务，不再重试
        except Exception:
            pass  # 连接恢复后会自动重试

    def run(self):
        while not self._stop.is_set():
            try:
                req = urllib.request.Request(
                    self.url, headers={"Cache-Control": "no-cache"})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    data = json.loads(r.read().decode("utf-8"))

                self._report_config()
                info = data.get("cover") or {}
                cid = info.get("id") if info.get("available") else None
                if cid and cid != self._cover_id:
                    self._load_cover(cid)
                with self._lock:
                    self.state = empty_state()
                    self.state.update(data)
                    self.state["error"] = None
                    self.state["local_ts"] = time.time()
            except Exception as e:
                self._config_reported = False  # PC 重启后重新上报配置
                with self._lock:
                    self.state["error"] = f"{type(e).__name__}: {e}"
            self._wake.wait(self.interval)
            self._wake.clear()

    def wake(self):
        """立即触发一次轮询（控制指令生效后调用，尽快同步暂停/切歌状态）。"""
        self._wake.set()

    def _load_cover(self, cid):
        try:
            req = urllib.request.Request(
                self.cover_url, headers={"Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=self.cover_timeout) as r:
                raw = r.read()
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            if self.cover_size:
                img = _square_cover(img, self.cover_size)
            with self._lock:
                self._cover = img
                self._cover_id = cid
        except Exception:
            pass

    def snapshot(self):
        with self._lock:
            return dict(self.state), self._cover

    def stop(self):
        self._stop.set()
