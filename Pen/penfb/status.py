#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后台轮询电脑状态接口的 HTTP 客户端。"""

import json
import threading
import time
import urllib.request


def _empty_state():
    return {
        "percent": None, "plugged": None, "charging": None,
        "no_battery": None, "cpu_percent": None, "mem_percent": None,
        "mem_used_gb": None, "mem_total_gb": None,
        "ts": 0.0, "err": None,
    }


class Poller(threading.Thread):
    """后台轮询电脑状态，主循环只读缓存，不阻塞渲染。"""

    def __init__(self, url, interval=2.0, timeout=1.5):
        super().__init__(daemon=True)
        self.url = url
        self.interval = interval
        self.timeout = timeout
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.state = _empty_state()

    def run(self):
        while not self._stop.is_set():
            try:
                req = urllib.request.Request(self.url,
                                             headers={"Cache-Control": "no-cache"})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    d = json.loads(r.read().decode("utf-8"))
                with self._lock:
                    self.state.update(d)
                    self.state["ts"] = time.time()
                    self.state["err"] = None
            except Exception as e:
                with self._lock:
                    self.state["err"] = f"{type(e).__name__}: {e}"
            self._stop.wait(self.interval)

    def snapshot(self):
        with self._lock:
            return dict(self.state)

    def stop(self):
        self._stop.set()
