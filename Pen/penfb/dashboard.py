#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三栏状态面板渲染：电池 / CPU / 内存。"""

from PIL import Image, ImageDraw

from .imaging import textlen


def battery_color(pct, plugged):
    if plugged:
        return (0, 200, 255)
    if pct is None:
        return (120, 120, 120)
    if pct <= 20:
        return (255, 60, 60)
    if pct <= 50:
        return (255, 200, 0)
    return (0, 220, 120)


def gauge_color(pct):
    if pct is None:
        return (120, 120, 120)
    if pct < 60:
        return (0, 220, 120)
    if pct < 85:
        return (255, 200, 0)
    return (255, 80, 80)


def draw_battery_icon(d, x, y, w, h, pct, color):
    r = max(3, h // 6)
    d.rounded_rectangle([x, y, x + w, y + h], radius=r,
                        outline=(230, 230, 230), width=max(2, h // 10))
    cap_w = max(4, w // 10)
    cap_h = max(4, h // 3)
    d.rounded_rectangle(
        [x + w, y + (h - cap_h) // 2, x + w + cap_w, y + (h + cap_h) // 2],
        radius=2, fill=(230, 230, 230))
    if pct is not None:
        p = max(0, min(100, pct))
        inset = 4
        x0, x1 = x + inset, x + w - inset
        y0, y1 = y + inset, y + h - inset
        fw = int((x1 - x0) * p / 100.0)
        if fw > 1:
            d.rectangle([x0, y0, x0 + fw, y1], fill=color)


def draw_bar(d, x, y, w, h, pct, color):
    d.rounded_rectangle([x, y, x + w, y + h], radius=h // 2,
                        outline=(70, 70, 80), width=1)
    if pct is not None and pct > 0:
        fw = int(w * max(0, min(100, pct)) / 100.0)
        if fw >= h:
            d.rounded_rectangle([x, y, x + fw, y + h], radius=h // 2, fill=color)


def render(W, H, state, fonts):
    img = Image.new("RGB", (W, H), (8, 8, 12))
    d = ImageDraw.Draw(img)
    big, small = fonts["big"], fonts["small"]
    tl = lambda s: textlen(d, s, small)

    for x in (204, 384):
        d.line([x, 10, x, H - 10], fill=(38, 38, 46))

    # ---- 电池 ----
    pct = state.get("percent")
    plugged = state.get("plugged")
    charging = state.get("charging")
    no_batt = state.get("no_battery")
    d.text((12, 6), "BATTERY", font=small, fill=(90, 90, 100))
    if pct is None:
        d.text((12, 30), "N/A", font=big, fill=(130, 130, 130))
    else:
        bcol = battery_color(pct, plugged)
        d.text((12, 30), f"{pct}%", font=big, fill=bcol)
        draw_battery_icon(d, 132, 44, 40, 20, pct, bcol)
    if no_batt:
        bst = "no battery"
    elif charging:
        bst = "charging"
    elif plugged:
        bst = "AC power" if (pct is None or pct < 99) else "AC / full"
    elif pct is not None:
        bst = "on battery"
    else:
        bst = "--"
    d.text((12, H - 32), bst, font=small, fill=(180, 180, 180))

    # ---- CPU ----
    cpu = state.get("cpu_percent")
    ccol = gauge_color(cpu)
    d.text((212, 6), "CPU", font=small, fill=(90, 90, 100))
    if cpu is None:
        d.text((212, 30), "--", font=big, fill=(130, 130, 130))
    else:
        d.text((212, 30), f"{cpu:.0f}%", font=big, fill=ccol)
    draw_bar(d, 212, 116, 164, 12, cpu, ccol)

    # ---- 内存 ----
    mem = state.get("mem_percent")
    mcol = gauge_color(mem)
    d.text((392, 6), "MEM", font=small, fill=(90, 90, 100))
    if mem is None:
        d.text((392, 30), "--", font=big, fill=(130, 130, 130))
    else:
        d.text((392, 30), f"{mem:.0f}%", font=big, fill=mcol)
    draw_bar(d, 392, 116, 158, 12, mem, mcol)
    used = state.get("mem_used_gb")
    total = state.get("mem_total_gb")
    if used is not None and total is not None:
        d.text((392, H - 32), f"{used:.1f}/{total:.0f} GB", font=small,
               fill=(150, 150, 160))

    # ---- 离线提示 ----
    if state.get("err"):
        d.text((W - tl("OFFLINE") - 10, 6), "OFFLINE", font=small,
               fill=(255, 90, 90))

    return img
