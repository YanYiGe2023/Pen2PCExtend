#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后台轮询电脑 /music 与 /music/cover，封面只在新歌时拉取并缓存于内存。"""

import io
import json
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


class MusicPoller(threading.Thread):
    """后台轮询音乐状态；主循环只读缓存，不阻塞渲染。"""

    def __init__(self, url, interval=2.0, timeout=1.5, cover_timeout=3.0):
        super().__init__(daemon=True)
        self.url = url
        self.cover_url = cover_url_from(url)
        self.interval = interval
        self.timeout = timeout
        self.cover_timeout = cover_timeout
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.state = empty_state()
        self._cover = None
        self._cover_id = None

    def run(self):
        while not self._stop.is_set():
            try:
                req = urllib.request.Request(
                    self.url, headers={"Cache-Control": "no-cache"})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    data = json.loads(r.read().decode("utf-8"))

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
                with self._lock:
                    self.state["error"] = f"{type(e).__name__}: {e}"
            self._stop.wait(self.interval)

    def _load_cover(self, cid):
        try:
            req = urllib.request.Request(
                self.cover_url, headers={"Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=self.cover_timeout) as r:
                raw = r.read()
            img = Image.open(io.BytesIO(raw)).convert("RGB")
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
