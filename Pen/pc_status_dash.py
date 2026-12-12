#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pc_status_dash.py —— 词典笔端：三栏常驻显示电脑电池 / CPU / 内存。
数据来自 pc_status_server.py 的 HTTP 接口。

实现已拆分到 penfb 包，本文件仅作为启动入口。

用法（词典笔上）:
    python pc_status_dash.py --url http://<电脑IP>:8765/status
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from penfb.apps import status_dash


if __name__ == "__main__":
    status_dash.main()
