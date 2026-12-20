#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""音乐面板渲染：左侧封面 + 右侧曲目/进度，底部一条系统状态。"""

from PIL import Image, ImageDraw

from .dashboard import battery_color, gauge_color
from .imaging import textlen

COVER_SIZE = 126
COVER_X = 8
COVER_Y = 6
TEXT_X = 146
STRIP_Y = 138
BG = (8, 8, 12)


def _fit_text(text, d, font, max_w):
    text = str(text or "")
    if textlen(d, text, font) <= max_w:
        return text
    out = ""
    for ch in text:
        if textlen(d, out + ch + "…", font) > max_w:
            break
        out += ch
    return out + "…"


def _marquee(img, d, x, y, text, font, max_w, color, t):
    """过长标题横向滚动；短标题直接显示。"""
    text = str(text or "")
    if textlen(d, text, font) <= max_w:
        d.text((x, y), text, font=font, fill=color)
        return
    height = getattr(font, "size", 18) + 8
    layer = Image.new("RGB", (max_w, height), BG)
    ld = ImageDraw.Draw(layer)
    w = textlen(ld, text, font)
    total = w + 40
    offset = int((t * 22.0) % total)
    ld.text((-offset, 0), text, font=font, fill=color)
    ld.text((-offset + total, 0), text, font=font, fill=color)
    img.paste(layer, (x, y))


def _square_cover(img, size):
    w, h = img.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    crop = img.crop((left, top, left + side, top + side))
    try:
        resample = Image.Resampling.LANCZOS
    except AttributeError:
        resample = Image.LANCZOS
    return crop.resize((size, size), resample)


def _system_strip(img, d, W, H, stats, fonts):
    small = fonts.get("small")
    d.line([0, STRIP_Y, W, STRIP_Y], fill=(40, 40, 48), width=1)
    y = STRIP_Y + 3

    pct = stats.get("percent")
    col = battery_color(pct, stats.get("plugged"))
    x = 10
    d.text((x, y), "BAT", font=small, fill=(90, 90, 100))
    x += textlen(d, "BAT", small) + 5
    d.text((x, y), f"{pct}%" if pct is not None else "--", font=small, fill=col)
    x += textlen(d, f"{pct}%" if pct is not None else "--", small) + 16

    cpu = stats.get("cpu_percent")
    col = gauge_color(cpu)
    d.text((x, y), "CPU", font=small, fill=(90, 90, 100))
    x += textlen(d, "CPU", small) + 5
    d.text((x, y), f"{cpu:.0f}%" if cpu is not None else "--", font=small, fill=col)
    x += textlen(d, f"{cpu:.0f}%" if cpu is not None else "--", small) + 16

    mem = stats.get("mem_percent")
    col = gauge_color(mem)
    d.text((x, y), "MEM", font=small, fill=(90, 90, 100))
    x += textlen(d, "MEM", small) + 5
    d.text((x, y), f"{mem:.0f}%" if mem is not None else "--", font=small, fill=col)

    if stats.get("err"):
        tag = "OFFLINE"
        d.text((W - textlen(d, tag, small) - 10, y), tag,
               font=small, fill=(255, 90, 90))


def render(W, H, music, stats, fonts, cover, t):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    title_font = fonts.get("music_title") or fonts["small"]
    artist_font = fonts.get("music_artist") or fonts["small"]
    small = fonts.get("music_small") or fonts["small"]
    tiny = fonts.get("music_tiny") or fonts["small"]

    # ---- 封面 ----
    if cover is not None:
        img.paste(_square_cover(cover, COVER_SIZE), (COVER_X, COVER_Y))
    else:
        d.rounded_rectangle(
            [COVER_X, COVER_Y, COVER_X + COVER_SIZE, COVER_Y + COVER_SIZE],
            radius=8, fill=(24, 24, 30))
        tag = "NO ART"
        d.text((COVER_X + (COVER_SIZE - textlen(d, tag, small)) // 2,
                COVER_Y + COVER_SIZE // 2 - 8), tag, font=small, fill=(90, 90, 100))

    max_w = W - TEXT_X - 12

    # ---- 曲目信息 ----
    _marquee(img, d, TEXT_X, 8, music.get("title") or "--", title_font,
             max_w, (245, 245, 250), t)

    artist = music.get("artist") or "--"
    album = music.get("album")
    artist_line = artist if not album else f"{artist}  ·  {album}"
    d.text((TEXT_X, 42), _fit_text(artist_line, d, artist_font, max_w),
           font=artist_font, fill=(175, 180, 190))

    state = (music.get("state") or "stoped").upper()
    source = music.get("source") or ""
    d.text((TEXT_X, 68), _fit_text(state + "  /  " + source, d, small, max_w),
           font=small, fill=(110, 180, 220))

    # ---- 进度 ----
    pos = music.get("position")
    rate = music.get("playback_rate")
    # 设备时钟可能与电脑不同步，优先用收到数据时的本地时间推进进度
    ts = music.get("local_ts") or music.get("ts")
    if pos is not None and rate and ts:
        pos = pos + max(0.0, t - ts) * rate
    dur = music.get("duration")
    if dur is not None and pos is not None:
        pos = min(pos, dur)
    frac = max(0.0, min(1.0, pos / dur)) if dur and pos is not None else 0.0

    bx0, bx1 = TEXT_X, W - 12
    by0, by1 = 94, 102
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=4,
                        outline=(60, 60, 70), width=1)
    fw = int((bx1 - bx0) * frac)
    if fw > 2:
        d.rounded_rectangle([bx0, by0, bx0 + fw, by1], radius=4,
                            fill=(0, 200, 255))

    def fmt(sec):
        if sec is None:
            return "--:--"
        sec = int(sec)
        return f"{sec // 60}:{sec % 60:02d}"

    d.text((TEXT_X, 108), f"{fmt(pos)} / {fmt(dur)}", font=tiny,
           fill=(150, 150, 160))

    # ---- 底部系统信息 ----
    _system_strip(img, d, W, H, stats, fonts)
    return img
