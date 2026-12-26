"""penapp: 词典笔端应用包（framebuffer 显示、状态/音乐轮询与面板渲染）。"""

from . import dashboard, fbdev, imaging, main, music, music_dash, rgb565, status

__all__ = [
    "dashboard",
    "fbdev",
    "imaging",
    "main",
    "music",
    "music_dash",
    "rgb565",
    "status",
]
