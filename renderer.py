"""1448x1072 (300 PPI) Landscape E-Ink grayscale dashboard renderer (Light & Dark themes)."""

from __future__ import annotations

import io
import math
import os
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from collectors import DashboardState

WIDTH = 1448
HEIGHT = 1072

FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def _palette(dark: bool) -> dict[str, int]:
    if dark:
        return {
            "bg": 0,
            "card_bg": 16,
            "bar_bg": 38,
            "muted": 145,
            "secondary": 200,
            "fg": 255,
            "pill_bg": 255,
            "pill_fg": 0,
        }
    return {
        "bg": 255,
        "card_bg": 255,
        "bar_bg": 240,
        "muted": 150,
        "secondary": 85,
        "fg": 0,
        "pill_bg": 0,
        "pill_fg": 255,
    }


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in candidates:
        path = FONT_DIR / name
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _format_mmss(seconds: float) -> str:
    total = max(0, int(seconds))
    mins, secs = divmod(total, 60)
    return f"{mins}:{secs:02d}"


def _contains_cjk(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (
            0x3000 <= code <= 0x30FF  # Japanese punctuation, Hiragana, Katakana
            or 0x4E00 <= code <= 0x9FFF  # CJK Unified Ideographs (Kanji / Hanzi)
            or 0xFF00 <= code <= 0xFFEF  # Fullwidth forms
        ):
            return True
    return False


def _contains_hangul(text: str) -> bool:
    for ch in text:
        if 0xAC00 <= ord(ch) <= 0xD7AF:
            return True
    return False


def _select_font(
    text: str,
    fonts: dict[str, ImageFont.FreeTypeFont],
    key: str,
) -> ImageFont.FreeTypeFont:
    if _contains_cjk(text):
        return fonts.get(f"{key}_cjk", fonts[key])
    if _contains_hangul(text):
        return fonts.get(f"{key}_kr", fonts[key])
    return fonts[key]


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    max_lines: int = 2,
) -> list[str]:
    if not text:
        return []

    # Tokenize: split on whitespace, but keep CJK characters individually wrappable
    tokens: list[str] = []
    buf = ""
    for ch in text:
        code = ord(ch)
        is_wide = (
            0x3000 <= code <= 0x30FF
            or 0x4E00 <= code <= 0x9FFF
            or 0xAC00 <= code <= 0xD7AF
            or 0xFF00 <= code <= 0xFFEF
        )
        if ch.isspace():
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(" ")
        elif is_wide:
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        else:
            buf += ch
    if buf:
        tokens.append(buf)

    lines: list[str] = []
    current = ""
    truncated = False

    for tok in tokens:
        if tok == " " and not current:
            continue
        candidate = current + tok
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            if current.strip():
                lines.append(current.rstrip())
                if len(lines) == max_lines:
                    truncated = True
                    current = ""
                    break
                current = "" if tok == " " else tok
            else:
                # Single Latin token wider than max_width
                trimmed = tok
                while len(trimmed) > 1 and draw.textlength(trimmed + "…", font=font) > max_width:
                    trimmed = trimmed[:-1]
                lines.append(trimmed + "…")
                current = ""
                if len(lines) == max_lines:
                    truncated = True
                    break

    if current.strip() and len(lines) < max_lines:
        lines.append(current.rstrip())

    if truncated and lines:
        last = lines[-1]
        if not last.endswith("…"):
            while len(last) > 1 and draw.textlength(last + "…", font=font) > max_width:
                last = last[:-1]
            lines[-1] = last.rstrip() + "…"

    return lines


def _draw_progress_bar(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    w: int,
    h: int,
    pct: float,
    pal: dict[str, int],
    radius: int = 4,
) -> None:
    clamped = max(0.0, min(100.0, pct))
    draw.rounded_rectangle([x, y, x + w, y + h], radius=radius, fill=pal["bar_bg"], outline=pal["fg"], width=2)
    fill_w = int((w - 4) * (clamped / 100.0))
    if fill_w > 4:
        draw.rounded_rectangle(
            [x + 2, y + 2, x + 2 + fill_w, y + h - 2],
            radius=max(1, radius - 1),
            fill=pal["fg"],
        )


def _draw_metric_card(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    w: int,
    h: int,
    label: str,
    value_str: str,
    pct: float,
    detail_left: str,
    detail_right: str,
    fonts: dict[str, ImageFont.FreeTypeFont],
    pal: dict[str, int],
    subtitle: str = "",
) -> None:
    draw.rounded_rectangle([x, y, x + w, y + h], radius=14, fill=pal["card_bg"], outline=pal["fg"], width=3)

    pad = 28
    draw.text((x + pad, y + 22), label, fill=pal["fg"], font=fonts["card_label"])
    if subtitle:
        lw = draw.textlength(label, font=fonts["card_label"])
        draw.text((x + pad + lw + 12, y + 25), f"·  {subtitle}", fill=pal["secondary"], font=fonts["card_sub"])
    val_w = draw.textlength(value_str, font=fonts["card_value"])
    draw.text((x + w - pad - val_w, y + 14), value_str, fill=pal["fg"], font=fonts["card_value"])

    bar_y = y + 104
    _draw_progress_bar(draw, x + pad, bar_y, w - 2 * pad, 22, pct, pal=pal, radius=6)

    detail_y = y + 148
    draw.text((x + pad, detail_y), detail_left, fill=pal["fg"], font=fonts["card_detail"])
    if detail_right:
        rw = draw.textlength(detail_right, font=fonts["card_detail"])
        draw.text((x + w - pad - rw, detail_y), detail_right, fill=pal["secondary"], font=fonts["card_detail"])


def _prepare_album_art(thumb_bytes: Optional[bytes], size: int, pal: dict[str, int]) -> Image.Image:
    if thumb_bytes:
        try:
            img = Image.open(io.BytesIO(thumb_bytes)).convert("L")
            img = ImageOps.fit(img, (size, size), method=Image.Resampling.LANCZOS)
            img = ImageEnhance.Contrast(img).enhance(1.25)
            img = img.quantize(colors=16, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG)
            return img.convert("L")
        except Exception:
            pass

    placeholder = Image.new("L", (size, size), pal["bar_bg"])
    d = ImageDraw.Draw(placeholder)
    cx, cy = size // 2, size // 2
    r_outer = int(size * 0.36)
    r_mid = int(size * 0.24)
    r_inner = int(size * 0.11)
    d.ellipse([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer], fill=pal["fg"])
    d.ellipse([cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid], outline=pal["muted"], width=2)
    d.ellipse([cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner], fill=pal["bg"], outline=pal["fg"], width=3)
    d.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=pal["fg"])
    return placeholder


def _draw_envelope_icon(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    fg: int,
    bg: int,
) -> int:
    """Draw a crisp 26x18 vector envelope icon (returns width used)."""
    w, h = 26, 18
    draw.rectangle([x, y, x + w, y + h], fill=bg, outline=fg, width=2)
    draw.line([(x + 1, y + 1), (x + w // 2, y + h // 2 + 2), (x + w - 1, y + 1)], fill=fg, width=2)
    return w


def _draw_battery_icon(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    pct: int,
    charging: bool,
    pal: dict[str, int],
) -> int:
    """Draw a crisp E-Ink battery icon (returns total width used)."""
    w, h = 36, 18
    nub_w, nub_h = 4, 8
    clamped = max(0, min(100, pct))
    # Outer shell
    draw.rounded_rectangle([x, y, x + w, y + h], radius=3, fill=pal["bg"], outline=pal["fg"], width=2)
    # Battery terminal nub
    nub_y = y + (h - nub_h) // 2
    draw.rectangle([x + w, nub_y, x + w + nub_w, nub_y + nub_h], fill=pal["fg"])
    # Inner charge fill
    inner_max = w - 6
    fill_w = int(inner_max * (clamped / 100.0))
    if fill_w > 0:
        draw.rectangle([x + 3, y + 3, x + 3 + fill_w, y + h - 3], fill=pal["fg"])
    return w + nub_w


def render_dashboard(
    state: DashboardState,
    use_12h: bool = True,
    port: int = 8080,
    dark: bool = False,
    kindle_bat: Optional[int] = None,
    kindle_charging: bool = False,
) -> Image.Image:
    pal = _palette(dark)
    img = Image.new("L", (WIDTH, HEIGHT), pal["bg"])
    draw = ImageDraw.Draw(img)

    fonts = {
        "micro": _load_font(["consolab.ttf", "segoeuib.ttf", "arialbd.ttf"], 21),
        "mail_bar": _load_font(["segoeuib.ttf", "arialbd.ttf"], 26),
        "time": _load_font(["bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf"], 158),
        "ampm": _load_font(["bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf"], 42),
        "date": _load_font(["seguisb.ttf", "segoeui.ttf", "arial.ttf"], 26),
        "weather": _load_font(["consolab.ttf", "segoeuib.ttf", "arialbd.ttf"], 21),
        "section": _load_font(["segoeuib.ttf", "arialbd.ttf"], 26),
        "section_cjk": _load_font(["YuGothB.ttc", "msyhbd.ttc", "segoeuib.ttf"], 24),
        "section_kr": _load_font(["malgunbd.ttf", "segoeuib.ttf"], 24),
        "card_label": _load_font(["segoeuib.ttf", "arialbd.ttf"], 26),
        "card_sub": _load_font(["seguisb.ttf", "segoeui.ttf", "arial.ttf"], 22),
        "card_value": _load_font(["bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf"], 54),
        "card_detail": _load_font(["consola.ttf", "segoeui.ttf", "arial.ttf"], 24),
        "track": _load_font(["segoeuib.ttf", "arialbd.ttf"], 44),
        "track_cjk": _load_font(["YuGothB.ttc", "msyhbd.ttc", "segoeuib.ttf"], 38),
        "track_kr": _load_font(["malgunbd.ttf", "segoeuib.ttf"], 38),
        "artist": _load_font(["seguisb.ttf", "segoeui.ttf", "arial.ttf"], 32),
        "artist_cjk": _load_font(["YuGothM.ttc", "msyh.ttc", "seguisb.ttf"], 28),
        "artist_kr": _load_font(["malgun.ttf", "seguisb.ttf"], 28),
        "album": _load_font(["segoeui.ttf", "arial.ttf"], 26),
        "album_cjk": _load_font(["YuGothR.ttc", "msyh.ttc", "segoeui.ttf"], 24),
        "album_kr": _load_font(["malgun.ttf", "segoeui.ttf"], 24),
        "pill": _load_font(["segoeuib.ttf", "arialbd.ttf"], 20),
    }

    margin = 48
    content_w = WIDTH - 2 * margin

    # ── Top Meta Bar ──────────────────────────────────────────────────────────
    y = 24
    pill_top = y - 8
    pill_h = 38
    pill_cy = pill_top + pill_h // 2
    bar_x = margin

    # Prominent Mail Notification on top-left (no hostname / "DESK DASHBOARD")
    if state.gmail.configured:
        if state.gmail.unread_count > 0:
            label = "1 NEW EMAIL" if state.gmail.unread_count == 1 else f"{state.gmail.unread_count} NEW EMAILS"
            tw = int(draw.textlength(label, font=fonts["mail_bar"]))
            pill_w = 16 + 26 + 10 + tw + 16
            draw.rounded_rectangle([bar_x, pill_top, bar_x + pill_w, pill_top + pill_h], radius=19, fill=pal["pill_bg"])
            _draw_envelope_icon(draw, bar_x + 16, pill_cy - 9, fg=pal["pill_fg"], bg=pal["pill_bg"])
            draw.text((bar_x + 16 + 26 + 10, pill_cy), label, fill=pal["pill_fg"], font=fonts["mail_bar"], anchor="lm")
            bar_x += pill_w + 14
        else:
            label = "NO NEW MAIL"
            _draw_envelope_icon(draw, bar_x, pill_cy - 9, fg=pal["secondary"], bg=pal["bg"])
            draw.text((bar_x + 34, pill_cy), label, fill=pal["secondary"], font=fonts["mail_bar"], anchor="lm")
            bar_x += 34 + int(draw.textlength(label, font=fonts["mail_bar"])) + 18

    if state.pc_locked:
        st_txt = "STANDBY"
        sw = int(draw.textlength(st_txt, font=fonts["micro"])) + 20
        draw.rounded_rectangle([bar_x, pill_top + 2, bar_x + sw, pill_top + pill_h - 2], radius=8, fill=pal["bg"], outline=pal["fg"], width=2)
        draw.text((bar_x + 10, pill_cy), st_txt, fill=pal["fg"], font=fonts["micro"], anchor="lm")
        bar_x += sw + 12

    # Audio / Mic mute alert pills
    mute_badges: list[str] = []
    if state.audio.mic_muted:
        mute_badges.append("MIC MUTED")
    if state.audio.vol_muted:
        mute_badges.append("VOL MUTED")
    for btxt in mute_badges:
        bw = int(draw.textlength(btxt, font=fonts["micro"])) + 20
        draw.rounded_rectangle([bar_x, pill_top + 2, bar_x + bw, pill_top + pill_h - 2], radius=8, fill=pal["pill_bg"])
        draw.text((bar_x + 10, pill_cy), btxt, fill=pal["pill_fg"], font=fonts["micro"], anchor="lm")
        bar_x += bw + 12

    # Right side: Uptime + Kindle Battery icon/percentage
    right_cursor = WIDTH - margin
    if kindle_bat is not None:
        chg_suffix = " CHG" if kindle_charging else (" LOW" if kindle_bat <= 20 else "")
        bat_str = f"{kindle_bat}%{chg_suffix}"
        bat_tw = draw.textlength(bat_str, font=fonts["micro"])
        draw.text(
            (right_cursor - bat_tw, y),
            bat_str,
            fill=pal["fg"] if (kindle_bat <= 20 or kindle_charging) else pal["secondary"],
            font=fonts["micro"],
        )
        right_cursor -= int(bat_tw) + 10
        icon_w = 40
        _draw_battery_icon(draw, right_cursor - icon_w, y + 2, kindle_bat, kindle_charging, pal)
        right_cursor -= icon_w + 18
        sep_str = "·"
        sep_w = draw.textlength(sep_str, font=fonts["micro"])
        draw.text((right_cursor - sep_w, y), sep_str, fill=pal["muted"], font=fonts["micro"])
        right_cursor -= int(sep_w) + 18

    right_meta = f"UPTIME {state.pc.uptime_str}"
    rw = draw.textlength(right_meta, font=fonts["micro"])
    draw.text((right_cursor - rw, y), right_meta, fill=pal["secondary"], font=fonts["micro"])
    draw.line([(margin, y + 34), (WIDTH - margin, y + 34)], fill=pal["fg"], width=2)

    # ── Upper Band: Clock + Weather (Left) | Expanded Media / Gmail (Right) ───
    hero_top = 78
    hero_bottom = 498
    split_x = 556

    # Left: 12-hour Clock, Date & Local Weather
    left_center_x = margin + (split_x - margin - 20) / 2
    if use_12h:
        time_str = state.now.strftime("%I:%M").lstrip("0") or "12:00"
        ampm_str = state.now.strftime("%p")
    else:
        time_str = state.now.strftime("%H:%M")
        ampm_str = ""

    time_w = draw.textlength(time_str, font=fonts["time"])
    ampm_w = draw.textlength(f" {ampm_str}", font=fonts["ampm"]) if ampm_str else 0
    total_time_w = time_w + ampm_w
    time_x = left_center_x - total_time_w / 2
    time_y = hero_top + 52
    draw.text((time_x, time_y), time_str, fill=pal["fg"], font=fonts["time"])
    if ampm_str:
        draw.text((time_x + time_w + 8, time_y + 100), ampm_str, fill=pal["secondary"], font=fonts["ampm"])

    date_str = state.now.strftime("%A, %d %B %Y").upper()
    date_w = draw.textlength(date_str, font=fonts["date"])
    draw.text((left_center_x - date_w / 2, time_y + 190), date_str, fill=pal["secondary"], font=fonts["date"])

    # Weather pill right beneath the date
    w = state.weather
    if w.available:
        city_prefix = f"{w.city.upper()} · " if w.city else ""
        weather_str = f"{city_prefix}{w.temp_c:.0f}°C · {w.condition.upper()} · {w.humidity_pct}% RH"
        ww = draw.textlength(weather_str, font=fonts["weather"])
        if ww > (split_x - margin - 28):
            weather_str = f"{w.temp_c:.0f}°C · {w.condition.upper()} · {w.humidity_pct}% RH"
            ww = draw.textlength(weather_str, font=fonts["weather"])
        wy = time_y + 244
        pill_pad_x = 18
        w_pill_h = 44
        px1 = left_center_x - ww / 2 - pill_pad_x
        px2 = left_center_x + ww / 2 + pill_pad_x
        draw.rounded_rectangle([px1, wy, px2, wy + w_pill_h], radius=22, fill=pal["bar_bg"], outline=pal["fg"], width=2)
        draw.text((left_center_x - ww / 2, wy + w_pill_h // 2), weather_str, fill=pal["fg"], font=fonts["weather"], anchor="lm")

    # Vertical divider between Clock & Spotify
    draw.line([(split_x, hero_top + 8), (split_x, hero_bottom - 8)], fill=pal["fg"], width=3)

    # Right: Spotify Now Playing — or Smart Swap to Gmail Inbox when Spotify is idle
    sp_x = split_x + 32
    sp_w = WIDTH - margin - sp_x
    media = state.media
    gmail = state.gmail
    show_gmail_panel = (not media.active) and gmail.configured

    if show_gmail_panel:
        draw.text((sp_x, hero_top + 6), "GMAIL INBOX", fill=pal["fg"], font=fonts["section"])
        if gmail.error:
            pill_text = "ERROR"
            pill_filled = False
        elif gmail.unread_count > 0:
            pill_text = f"{gmail.unread_count} UNREAD"
            pill_filled = True
        else:
            pill_text = "ALL CAUGHT UP"
            pill_filled = False

        pill_tw = draw.textlength(pill_text, font=fonts["pill"])
        pill_w = int(pill_tw) + 30
        pill_h = 34
        pill_x = WIDTH - margin - pill_w
        pill_y = hero_top + 4
        if pill_filled:
            draw.rounded_rectangle([pill_x, pill_y, pill_x + pill_w, pill_y + pill_h], radius=17, fill=pal["pill_bg"])
            draw.text((pill_x + 15, pill_y + 6), pill_text, fill=pal["pill_fg"], font=fonts["pill"])
        else:
            draw.rounded_rectangle(
                [pill_x, pill_y, pill_x + pill_w, pill_y + pill_h],
                radius=17,
                fill=pal["bg"],
                outline=pal["fg"],
                width=2,
            )
            draw.text((pill_x + 15, pill_y + 6), pill_text, fill=pal["fg"], font=fonts["pill"])

        mail_y = hero_top + 64
        if gmail.error:
            draw.text((sp_x, mail_y + 20), "Unable to reach Gmail", fill=pal["fg"], font=fonts["artist"])
            draw.text((sp_x, mail_y + 62), gmail.error, fill=pal["muted"], font=fonts["album"])
        elif gmail.unread_count == 0:
            draw.text((sp_x, mail_y + 68), "Inbox Zero", fill=pal["fg"], font=fonts["track"])
            draw.text((sp_x, mail_y + 124), "No unread emails right now.", fill=pal["secondary"], font=fonts["artist"])
        else:
            for idx, item in enumerate(gmail.messages[:3]):
                row_y = mail_y + idx * 102
                draw.rounded_rectangle(
                    [sp_x, row_y, WIDTH - margin, row_y + 88],
                    radius=10,
                    fill=pal["card_bg"],
                    outline=pal["muted"],
                    width=2,
                )
                sender_font = _select_font(item.sender, fonts, "section")
                subj_font = _select_font(item.subject, fonts, "album")
                sender_line = _wrap_text(draw, item.sender, sender_font, sp_w - 32, max_lines=1)
                subj_line = _wrap_text(draw, item.subject, subj_font, sp_w - 32, max_lines=1)
                draw.text((sp_x + 18, row_y + 12), sender_line[0] if sender_line else "", fill=pal["fg"], font=sender_font)
                draw.text((sp_x + 18, row_y + 48), subj_line[0] if subj_line else "", fill=pal["secondary"], font=subj_font)
    else:
        header_label = "SPOTIFY" if (not media.active or media.is_spotify) else f"NOW PLAYING · {media.source_name}"
        draw.text((sp_x, hero_top + 6), header_label, fill=pal["fg"], font=fonts["section"])

        pill_text = media.status if media.active else "IDLE"
        pill_tw = draw.textlength(pill_text, font=fonts["pill"])
        pill_w = int(pill_tw) + 30
        pill_h = 34
        pill_x = WIDTH - margin - pill_w
        pill_y = hero_top + 4
        if pill_text == "PLAYING":
            draw.rounded_rectangle([pill_x, pill_y, pill_x + pill_w, pill_y + pill_h], radius=17, fill=pal["pill_bg"])
            draw.text((pill_x + 15, pill_y + 6), pill_text, fill=pal["pill_fg"], font=fonts["pill"])
        else:
            draw.rounded_rectangle(
                [pill_x, pill_y, pill_x + pill_w, pill_y + pill_h],
                radius=17,
                fill=pal["bg"],
                outline=pal["fg"],
                width=2,
            )
            draw.text((pill_x + 15, pill_y + 6), pill_text, fill=pal["fg"], font=fonts["pill"])

        art_size = 334
        art_x = sp_x
        art_y = hero_top + 60
        art_img = _prepare_album_art(media.thumbnail_bytes if media.active else None, art_size, pal)
        img.paste(art_img, (art_x, art_y))
        draw.rectangle([art_x, art_y, art_x + art_size, art_y + art_size], outline=pal["fg"], width=3)

        info_x = art_x + art_size + 32
        info_w = WIDTH - margin - info_x

        if media.active:
            title_text = media.title or "Unknown Track"
            title_font = _select_font(title_text, fonts, "track")
            title_lines = _wrap_text(draw, title_text, title_font, info_w, max_lines=2)
            ty = art_y + 8
            for line in title_lines:
                draw.text((info_x, ty), line, fill=pal["fg"], font=title_font)
                ty += 56

            artist_text = media.artist or "Unknown Artist"
            artist_font = _select_font(artist_text, fonts, "artist")
            artist_lines = _wrap_text(draw, artist_text, artist_font, info_w, max_lines=2)
            ty += 12
            for line in artist_lines:
                draw.text((info_x, ty), line, fill=pal["secondary"], font=artist_font)
                ty += 40

            if media.album:
                album_font = _select_font(media.album, fonts, "album")
                album_lines = _wrap_text(draw, media.album, album_font, info_w, max_lines=1)
                ty += 10
                draw.text((info_x, ty), album_lines[0], fill=pal["muted"], font=album_font)

            if media.duration_sec > 0:
                prog_pct = (media.position_sec / media.duration_sec) * 100.0
                bar_y = art_y + art_size - 44
                _draw_progress_bar(draw, info_x, bar_y, info_w, 14, prog_pct, pal=pal, radius=5)
                pos_s = _format_mmss(media.position_sec)
                dur_s = _format_mmss(media.duration_sec)
                draw.text((info_x, bar_y + 20), pos_s, fill=pal["secondary"], font=fonts["card_detail"])
                dw = draw.textlength(dur_s, font=fonts["card_detail"])
                draw.text((info_x + info_w - dw, bar_y + 20), dur_s, fill=pal["secondary"], font=fonts["card_detail"])
        else:
            draw.text((info_x, art_y + 92), "Nothing Playing", fill=pal["fg"], font=fonts["track"])
            draw.text((info_x, art_y + 154), "Play a track on Spotify", fill=pal["secondary"], font=fonts["artist"])
            draw.text((info_x, art_y + 198), "or set up gmail_config.json", fill=pal["muted"], font=fonts["album"])

    # ── Heavy Section Divider ─────────────────────────────────────────────────
    div_y = 516
    draw.line([(margin, div_y), (WIDTH - margin, div_y)], fill=pal["fg"], width=4)

    # ── Lower Band: PC Telemetry (2x2 Grid — uses full lower canvas) ──────────
    sec_y = div_y + 20
    draw.text((margin, sec_y), "PC TELEMETRY", fill=pal["fg"], font=fonts["section"])
    if state.gaming.active:
        gx = margin + int(draw.textlength("PC TELEMETRY", font=fonts["section"])) + 16
        g_txt = "GAMING"
        gw = int(draw.textlength(g_txt, font=fonts["pill"])) + 24
        draw.rounded_rectangle([gx, sec_y - 1, gx + gw, sec_y + 31], radius=16, fill=pal["pill_bg"])
        draw.text((gx + 12, sec_y + 15), g_txt, fill=pal["pill_fg"], font=fonts["pill"], anchor="lm")

    grid_y = sec_y + 46
    gap_x = 28
    gap_y = 24
    card_w = (content_w - gap_x) // 2
    card_h = 212

    # CPU Card (name next to header; temp + session max when gaming + wattage below)
    cpu_temp_str = f"{state.pc.cpu_temp_c:.0f}°C" if state.pc.cpu_temp_c is not None else "--°C"
    cpu_max_part = (
        f" (MAX {state.gaming.cpu_max_temp_c:.0f}°)"
        if (state.gaming.active and state.gaming.cpu_max_temp_c is not None)
        else ""
    )
    cpu_watt_part = f" · {state.pc.cpu_watts:.0f}W" if state.pc.cpu_watts is not None else ""
    _draw_metric_card(
        draw,
        margin,
        grid_y,
        card_w,
        card_h,
        label="CPU",
        subtitle=state.pc.cpu_name[:22],
        value_str=f"{state.pc.cpu_pct:.0f}%",
        pct=state.pc.cpu_pct,
        detail_left=f"{cpu_temp_str}{cpu_max_part}{cpu_watt_part}",
        detail_right=f"{state.pc.cpu_freq_ghz:.2f} GHz",
        fonts=fonts,
        pal=pal,
    )

    # GPU Card (name next to header; temp + session max when gaming + wattage below)
    gpu = state.pc.gpu
    if gpu.available:
        gpu_val = f"{gpu.util_pct:.0f}%"
        gpu_pct = gpu.util_pct
        gpu_sub = gpu.name[:22]
        gpu_max_part = (
            f" (MAX {state.gaming.gpu_max_temp_c:.0f}°)"
            if (state.gaming.active and state.gaming.gpu_max_temp_c is not None)
            else ""
        )
        gpu_watt_part = f" · {gpu.power_w:.0f}W" if gpu.power_w is not None else ""
        gpu_left = f"{gpu.temp_c:.0f}°C{gpu_max_part}{gpu_watt_part}"
        gpu_right = f"{gpu.mem_used_gb:.1f} / {gpu.mem_total_gb:.0f} GB"
    else:
        gpu_val = "N/A"
        gpu_pct = 0.0
        gpu_sub = ""
        gpu_left = "No NVIDIA GPU"
        gpu_right = ""

    _draw_metric_card(
        draw,
        margin + card_w + gap_x,
        grid_y,
        card_w,
        card_h,
        label="GPU",
        subtitle=gpu_sub,
        value_str=gpu_val,
        pct=gpu_pct,
        detail_left=gpu_left,
        detail_right=gpu_right,
        fonts=fonts,
        pal=pal,
    )

    # Memory Card
    row2_y = grid_y + card_h + gap_y
    _draw_metric_card(
        draw,
        margin,
        row2_y,
        card_w,
        card_h,
        label="MEMORY",
        value_str=f"{state.pc.ram_pct:.0f}%",
        pct=state.pc.ram_pct,
        detail_left=f"{state.pc.ram_used_gb:.1f} / {state.pc.ram_total_gb:.1f} GB",
        detail_right="RAM",
        fonts=fonts,
        pal=pal,
    )

    # Network Card (with Ping next to header)
    total_mbps = state.pc.net_down_mbps + state.pc.net_up_mbps
    net_bar_pct = min(100.0, (math.log10(1.0 + total_mbps) / math.log10(1001.0)) * 100.0) if total_mbps > 0 else 0.0
    net_val = f"{total_mbps:.0f} Mbps" if total_mbps >= 100 else f"{total_mbps:.1f} Mbps"
    ping_sub = f"PING {state.pc.ping_ms}ms" if state.pc.ping_ms is not None else ""
    _draw_metric_card(
        draw,
        margin + card_w + gap_x,
        row2_y,
        card_w,
        card_h,
        label="NETWORK",
        subtitle=ping_sub,
        value_str=net_val,
        pct=net_bar_pct,
        detail_left=f"↓ {state.pc.net_down_mbps:.1f}  ↑ {state.pc.net_up_mbps:.1f} Mbps",
        detail_right=f"Σ {state.pc.net_rx_gb + state.pc.net_tx_gb:.1f} GB",
        fonts=fonts,
        pal=pal,
    )

    return img


def render_png_bytes(
    state: DashboardState,
    use_12h: bool = True,
    port: int = 8080,
    rotate: int = 0,
    dark: bool = False,
    kindle_bat: Optional[int] = None,
    kindle_charging: bool = False,
) -> bytes:
    img = render_dashboard(
        state,
        use_12h=use_12h,
        port=port,
        dark=dark,
        kindle_bat=kindle_bat,
        kindle_charging=kindle_charging,
    )
    if rotate in (90, 180, 270):
        img = img.rotate(rotate, expand=True)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
