#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""音乐面板渲染：左侧封面 + 右侧曲目/进度，底部一条系统状态。"""

from functools import lru_cache

from PIL import Image, ImageDraw

from .dashboard import battery_color, gauge_color
from .imaging import textlen

COVER_SIZE = 126
COVER_X = 8
COVER_Y = 6
TEXT_X = 146
STRIP_Y = 138
BG = (8, 8, 12)

# 单核设备上 FreeType 布局很慢（每次 textlength 数毫秒），且曲目信息每 2 秒才更新一次。
# 缓存字符/字符串宽度与帧结果，使绝大多数帧只需查表 + 贴图。
@lru_cache(maxsize=256)
def _char_width(font, ch):
    return font.getlength(ch)


@lru_cache(maxsize=256)
def _text_width(text, font):
    return font.getlength(text)


@lru_cache(maxsize=64)
def _fit_text_cached(text, font, max_w):
    """按字符宽度表一次性累加，避免逐字重复对整串做 FreeType layout。"""
    if _text_width(text, font) <= max_w:
        return text
    ell_w = _text_width("…", font)
    out = ""
    w = 0.0
    for ch in text:
        cw = _char_width(font, ch)
        if w + cw + ell_w > max_w:
            break
        out += ch
        w += cw
    return out + "…"


def _fit_text(text, d, font, max_w):
    return _fit_text_cached(str(text or ""), font, max_w)


@lru_cache(maxsize=8)
def _scroll_strip(text, font, max_w, color):
    """预渲染滚动标题长条（两份文本拼接），每帧只需裁剪贴图。"""
    height = getattr(font, "size", 18) + 8
    w = _text_width(text, font)
    total = int(w) + 40
    strip = Image.new("RGB", (total + max_w, height), BG)
    sd = ImageDraw.Draw(strip)
    sd.text((0, 0), text, font=font, fill=color)
    sd.text((total, 0), text, font=font, fill=color)
    return strip, total


def _marquee(img, d, x, y, text, font, max_w, color, t):
    """过长标题横向滚动；短标题直接显示。"""
    text = str(text or "")
    if _text_width(text, font) <= max_w:
        d.text((x, y), text, font=font, fill=color)
        return
    strip, total = _scroll_strip(text, font, max_w, color)
    offset = int((t * 22.0) % total)
    img.paste(strip.crop((offset, 0, offset + max_w, strip.height)), (x, y))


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


# 帧缓存：键包含所有决定画面的显示内容，绝大多数帧（10fps）直接命中。
_FRAME_CACHE = {}
_FRAME_CACHE_MAX = 4


def render(W, H, music, stats, fonts, cover, t):
    title_font = fonts.get("music_title") or fonts["small"]
    artist_font = fonts.get("music_artist") or fonts["small"]
    small = fonts.get("music_small") or fonts["small"]
    tiny = fonts.get("music_tiny") or fonts["small"]

    title = str(music.get("title") or "--")
    artist = music.get("artist") or "--"
    album = music.get("album")
    artist_line = artist if not album else f"{artist}  ·  {album}"
    state_line = (music.get("state") or "stoped").upper() + "  /  " + (music.get("source") or "")

    # 进度
    pos = music.get("position")
    rate = music.get("playback_rate")
    # 设备时钟可能与电脑不同步，优先用收到数据时的本地时间推进进度
    ts = music.get("local_ts") or music.get("ts")
    if pos is not None and rate and ts:
        pos = pos + max(0.0, t - ts) * rate
    dur = music.get("duration")
    if dur is not None and pos is not None:
        pos = min(pos, dur)

    def fmt(sec):
        if sec is None:
            return "--:--"
        sec = int(sec)
        return f"{sec // 60}:{sec % 60:02d}"

    bx0, bx1 = TEXT_X, W - 12
    frac = max(0.0, min(1.0, pos / dur)) if dur and pos is not None else 0.0
    fw = int((bx1 - bx0) * frac)
    time_str = f"{fmt(pos)} / {fmt(dur)}"

    # 只按实际显示字符做键：CPU/MEM 是取整显示的，避免浮点微变触发整帧重绘
    def shown_pct(v):
        return f"{v:.0f}" if v is not None else "--"

    strip_key = (stats.get("percent"), stats.get("plugged"),
                 shown_pct(stats.get("cpu_percent")),
                 shown_pct(stats.get("mem_percent")),
                 bool(stats.get("err")))

    max_w = W - TEXT_X - 12
    title_w = _text_width(title, title_font)
    marquee_offset = int((t * 22.0) % (int(title_w) + 40)) if title_w > max_w else None
    cover_key = id(cover) if cover is not None else None

    key = (W, H, title, artist_line, state_line, cover_key, fw, time_str,
           strip_key, marquee_offset, id(title_font), id(artist_font),
           id(small), id(tiny))
    img = _FRAME_CACHE.get(key)
    if img is not None:
        return img

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # ---- 封面 ----
    # 正常路径下 PC 已按 COVER_SIZE 缩放、MusicPoller 保证尺寸匹配，直接贴图
    if cover is not None:
        if cover.size == (COVER_SIZE, COVER_SIZE):
            img.paste(cover, (COVER_X, COVER_Y))
        else:
            from .music import _square_cover
            img.paste(_square_cover(cover, COVER_SIZE), (COVER_X, COVER_Y))
    else:
        d.rounded_rectangle(
            [COVER_X, COVER_Y, COVER_X + COVER_SIZE, COVER_Y + COVER_SIZE],
            radius=8, fill=(24, 24, 30))
        tag = "NO ART"
        d.text((COVER_X + (COVER_SIZE - textlen(d, tag, small)) // 2,
                COVER_Y + COVER_SIZE // 2 - 8), tag, font=small, fill=(90, 90, 100))

    # ---- 曲目信息 ----
    _marquee(img, d, TEXT_X, 8, title, title_font,
             max_w, (245, 245, 250), t)

    d.text((TEXT_X, 42), _fit_text(artist_line, d, artist_font, max_w),
           font=artist_font, fill=(175, 180, 190))

    d.text((TEXT_X, 68), _fit_text(state_line, d, small, max_w),
           font=small, fill=(110, 180, 220))

    # ---- 进度 ----
    by0, by1 = 94, 102
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=4,
                        outline=(60, 60, 70), width=1)
    if fw > 2:
        d.rounded_rectangle([bx0, by0, bx0 + fw, by1], radius=4,
                            fill=(0, 200, 255))

    d.text((TEXT_X, 108), time_str, font=tiny, fill=(150, 150, 160))

    # ---- 底部系统信息 ----
    _system_strip(img, d, W, H, stats, fonts)

    if len(_FRAME_CACHE) >= _FRAME_CACHE_MAX:
        _FRAME_CACHE.clear()
    _FRAME_CACHE[key] = img
    return img
