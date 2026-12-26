#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""向电脑端 POST /control 发送播放控制指令（后台线程，不阻塞渲染）。"""

import json
import queue
import sys
import threading
import time
import urllib.request


def control_url_from(status_url):
    """由 /status 地址推导 /control 地址。"""
    url = status_url.strip()
    if url.endswith("/status"):
        return url[:-len("/status")] + "/control"
    if url.endswith("/"):
        return url + "control"
    return url + "/control"


class Controller:
    """单工作线程串行发送控制请求，只保留最近一次结果供 UI 显示反馈。"""

    def __init__(self, url, timeout=2.0, token=None, on_done=None):
        self.url = url
        self.timeout = timeout
        self.token = token
        self._on_done = on_done
        self._q = queue.Queue(maxsize=8)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._feedback = {"action": None, "text": "", "ok": None, "ts": 0.0}
        threading.Thread(target=self._run, daemon=True).start()

    def send(self, action, **params):
        """入队一个控制动作；队列满时丢弃最旧的待发请求。"""
        try:
            self._q.put_nowait((action, params))
        except queue.Full:
            try:
                self._q.get_nowait()
            except queue.Empty:
                pass
            try:
                self._q.put_nowait((action, params))
            except queue.Full:
                pass
        with self._lock:
            self._feedback = {"action": action, "text": "…", "ok": None,
                              "ts": time.time()}

    def _run(self):
        while not self._stop.is_set():
            try:
                action, params = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            payload = {"action": action}
            payload.update(params)
            try:
                body = json.dumps(payload).encode("utf-8")
                headers = {"Content-Type": "application/json"}
                if self.token:
                    headers["X-Control-Token"] = self.token
                req = urllib.request.Request(
                    self.url, data=body, method="POST", headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    result = json.loads(r.read().decode("utf-8"))
                ok = bool(result.get("ok"))
                text = "OK" if ok else "ERR"
                if not ok:
                    print(f"[control] {action} 失败: {result.get('error') or result.get('detail')}",
                          file=sys.stderr)
            except Exception as e:
                ok, text = False, "ERR"
                print(f"[control] {action} 请求失败: {type(e).__name__}: {e}",
                      file=sys.stderr)
            with self._lock:
                self._feedback = {"action": action, "text": text, "ok": ok,
                                  "ts": time.time()}
            if self._on_done:
                self._on_done()
            self._q.task_done()

    def snapshot(self):
        with self._lock:
            return dict(self._feedback)

    def stop(self):
        self._stop.set()
