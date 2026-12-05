"""4:5 Split Bar (Framed Split) layout schema, sanitization, and shared geometry helper.

Pure stdlib module with zero external dependencies so both template validation and FFmpeg rendering
compute identical pixel coordinates at 1080x1920 (or any target canvas size). The JavaScript twin
`computeFramedSplitGeometry` in web/index.html mirrors this logic line-for-line for 100% preview/export parity.
"""
import copy
import math
import re

REF_W = 1080
REF_H = 1920

# Exact 4:5 active container (1080x1350) centered on 1080x1920 -> top & bottom bars = 285 px = 14.84375%
DEFAULT_BAR_PCT = 285.0 / REF_H * 100.0  # 14.84375

ASPECT_PRESETS = {
    "4:5": (DEFAULT_BAR_PCT, DEFAULT_BAR_PCT),           # 1080x1350 (285 px top & bottom)
    "1:1": (420.0 / REF_H * 100.0, 420.0 / REF_H * 100.0),  # 1080x1080 (420 px = 21.875%)
    "3:4": (240.0 / REF_H * 100.0, 240.0 / REF_H * 100.0),  # 1080x1440 (240 px = 12.5%)
    "9:16": (0.0, 0.0),                                  # 1080x1920 (0 px bars)
}
VALID_ASPECTS = ("4:5", "1:1", "3:4", "9:16", "custom")
VALID_BG_TYPES = ("solid", "blur")
VALID_CANVAS_MODES = ("9:16", "active")
VALID_SEP_STYLES = ("flat", "glow", "shadow")
VALID_ORDERS = ("cam_top", "game_top")
VALID_ALIGNS = ("left", "center", "right")


def default_config() -> dict:
    """Return a fresh copy of the exact pro-clipper 4:5 Split Bar defaults."""
    return {
        "aspectPreset": "4:5",
        "topBarPct": DEFAULT_BAR_PCT,
        "bottomBarPct": DEFAULT_BAR_PCT,
        "linkBars": True,
        "verticalOffsetPct": 0.0,
        "barBgColor": "000000",
        "barBgType": "solid",
        "barBlurStrength": 18,
        "exportCanvasMode": "9:16",
        "separator": {
            "show": True,
            "thickness": 8,
            "widthPct": 100,
            "color": "FFFFFF",
            "opacity": 100,
            "radius": 0,
            "style": "flat",
            "glowIntensity": 50,
            "gap": 0,
        },
        "splitRatio": 50.0,
        "order": "cam_top",
        "linkWidths": True,
        "camWidthPct": 100,
        "camAlign": "center",
        "gameWidthPct": 100,
        "gameAlign": "center",
        "linkPanelStyle": True,
        "camRadius": 0,
        "camBorderWidth": 0,
        "camBorderColor": "FFFFFF",
        "gameRadius": 0,
        "gameBorderWidth": 0,
        "gameBorderColor": "FFFFFF",
        "camFraming": {"zoom": 100, "panX": 0, "panY": 0},
        "gameFraming": {"zoom": 100, "panX": 0, "panY": 0},
    }


def _hex(v, d: str) -> str:
    s = str(v or "").strip().lstrip("#").upper()
    return s if re.fullmatch(r"[0-9A-F]{6}", s) else d


def _int(v, lo: int, hi: int, d: int) -> int:
    try:
        return max(lo, min(hi, int(round(float(v)))))
    except (TypeError, ValueError):
        return d


def _flt(v, lo: float, hi: float, d: float, digits: int = 5) -> float:
    try:
        x = float(v)
        if not math.isfinite(x):
            return d
        return round(max(lo, min(hi, x)), digits)
    except (TypeError, ValueError):
        return d


def _r(v: float) -> int:
    """Round half toward +inf, matching JavaScript Math.round for 100% Python/JS pixel parity."""
    return int(math.floor(v + 0.5))


def _even(v: float) -> int:
    return max(2, _r(v / 2.0) * 2)


def detect_aspect_preset(top_pct: float, bottom_pct: float, vertical_offset: float = 0.0) -> str:
    if abs(vertical_offset) > 0.05:
        return "custom"
    for key, (t, b) in ASPECT_PRESETS.items():
        if abs(top_pct - t) <= 0.12 and abs(bottom_pct - b) <= 0.12:
            return key
    return "custom"


def clean_config(raw) -> dict:
    """Validate and clamp a framedSplitConfig dict, filling missing keys with defaults."""
    base = default_config()
    if not isinstance(raw, dict):
        return base

    top_pct = _flt(raw.get("topBarPct"), 0.0, 35.0, base["topBarPct"])
    link_bars = bool(raw.get("linkBars", base["linkBars"]))
    bottom_pct = top_pct if link_bars and "bottomBarPct" not in raw else _flt(raw.get("bottomBarPct"), 0.0, 35.0, base["bottomBarPct"])
    if link_bars:
        bottom_pct = top_pct
    v_off = _flt(raw.get("verticalOffsetPct"), -100.0, 100.0, base["verticalOffsetPct"], digits=2)

    aspect = raw.get("aspectPreset")
    if aspect not in VALID_ASPECTS:
        aspect = detect_aspect_preset(top_pct, bottom_pct, v_off)
    else:
        aspect = detect_aspect_preset(top_pct, bottom_pct, v_off)

    sep_raw = raw.get("separator") if isinstance(raw.get("separator"), dict) else {}
    sb = base["separator"]
    separator = {
        "show": bool(sep_raw.get("show", sb["show"])),
        "thickness": _int(sep_raw.get("thickness"), 0, 40, sb["thickness"]),
        "widthPct": _int(sep_raw.get("widthPct"), 10, 100, sb["widthPct"]),
        "color": _hex(sep_raw.get("color"), sb["color"]),
        "opacity": _int(sep_raw.get("opacity"), 0, 100, sb["opacity"]),
        "radius": _int(sep_raw.get("radius"), 0, 20, sb["radius"]),
        "style": sep_raw.get("style") if sep_raw.get("style") in VALID_SEP_STYLES else sb["style"],
        "glowIntensity": _int(sep_raw.get("glowIntensity"), 0, 100, sb["glowIntensity"]),
        "gap": _int(sep_raw.get("gap"), 0, 24, sb["gap"]),
    }

    link_widths = bool(raw.get("linkWidths", base["linkWidths"]))
    cam_w = _int(raw.get("camWidthPct"), 40, 100, base["camWidthPct"])
    cam_align = raw.get("camAlign") if raw.get("camAlign") in VALID_ALIGNS else base["camAlign"]
    game_w = cam_w if link_widths else _int(raw.get("gameWidthPct"), 40, 100, base["gameWidthPct"])
    game_align = cam_align if link_widths else (raw.get("gameAlign") if raw.get("gameAlign") in VALID_ALIGNS else base["gameAlign"])

    link_style = bool(raw.get("linkPanelStyle", base["linkPanelStyle"]))
    cam_r = _int(raw.get("camRadius"), 0, 48, base["camRadius"])
    cam_bw = _int(raw.get("camBorderWidth"), 0, 16, base["camBorderWidth"])
    cam_bc = _hex(raw.get("camBorderColor"), base["camBorderColor"])
    game_r = cam_r if link_style else _int(raw.get("gameRadius"), 0, 48, base["gameRadius"])
    game_bw = cam_bw if link_style else _int(raw.get("gameBorderWidth"), 0, 16, base["gameBorderWidth"])
    game_bc = cam_bc if link_style else _hex(raw.get("gameBorderColor"), base["gameBorderColor"])

    def _framing(f):
        f = f if isinstance(f, dict) else {}
        return {
            "zoom": _int(f.get("zoom"), 100, 250, 100),
            "panX": _int(f.get("panX"), -50, 50, 0),
            "panY": _int(f.get("panY"), -50, 50, 0),
        }

    return {
        "aspectPreset": aspect,
        "topBarPct": top_pct,
        "bottomBarPct": bottom_pct,
        "linkBars": link_bars,
        "verticalOffsetPct": v_off,
        "barBgColor": _hex(raw.get("barBgColor"), base["barBgColor"]),
        "barBgType": raw.get("barBgType") if raw.get("barBgType") in VALID_BG_TYPES else base["barBgType"],
        "barBlurStrength": _int(raw.get("barBlurStrength"), 2, 40, base["barBlurStrength"]),
        "exportCanvasMode": raw.get("exportCanvasMode") if raw.get("exportCanvasMode") in VALID_CANVAS_MODES else base["exportCanvasMode"],
        "separator": separator,
        "splitRatio": _flt(raw.get("splitRatio"), 20.0, 80.0, base["splitRatio"], digits=1),
        "order": raw.get("order") if raw.get("order") in VALID_ORDERS else base["order"],
        "linkWidths": link_widths,
        "camWidthPct": cam_w,
        "camAlign": cam_align,
        "gameWidthPct": game_w,
        "gameAlign": game_align,
        "linkPanelStyle": link_style,
        "camRadius": cam_r,
        "camBorderWidth": cam_bw,
        "camBorderColor": cam_bc,
        "gameRadius": game_r,
        "gameBorderWidth": game_bw,
        "gameBorderColor": game_bc,
        "camFraming": _framing(raw.get("camFraming")),
        "gameFraming": _framing(raw.get("gameFraming")),
    }


def _align_x(panel_w: int, canvas_w: int, align: str) -> int:
    if align == "left":
        return 0
    if align == "right":
        return max(0, canvas_w - panel_w)
    return max(0, _r((canvas_w - panel_w) / 2.0))


def compute_framed_split_geometry(config, canvas_w: int = REF_W, canvas_h: int = REF_H) -> dict:
    """Compute exact pixel geometry for the 4:5 Split Bar layout.

    Returns exact rects for the output canvas, top/bottom bars, active container, facecam panel,
    gameplay panel, center separator bar, and default heading/caption Y coordinates.
    """
    cfg = clean_config(config)
    cw = _even(canvas_w)
    ch = _even(canvas_h)
    sx = cw / float(REF_W)
    sy = ch / float(REF_H)

    base_top = _r(ch * cfg["topBarPct"] / 100.0)
    base_bottom = _r(ch * cfg["bottomBarPct"] / 100.0)
    if base_top + base_bottom > ch - 120:
        excess = base_top + base_bottom - (ch - 120)
        base_top = max(0, base_top - excess // 2)
        base_bottom = max(0, base_bottom - (excess - excess // 2))

    active_h = ch - base_top - base_bottom
    v_off = cfg["verticalOffsetPct"]
    if base_top + base_bottom > 0:
        shift = _r((v_off / 100.0) * base_top) if v_off < 0 else _r((v_off / 100.0) * base_bottom)
    else:
        shift = 0
    active_top = max(0, min(ch - active_h, base_top + shift))
    top_bar_h = active_top
    bottom_bar_h = max(0, ch - active_top - active_h)

    if cfg["exportCanvasMode"] == "active":
        out_w = cw
        out_h = _even(active_h)
        container_top = 0
        container_h = out_h
        out_top_bar = 0
        out_bottom_bar = 0
    else:
        out_w = cw
        out_h = ch
        container_top = active_top
        container_h = active_h
        out_top_bar = top_bar_h
        out_bottom_bar = bottom_bar_h

    sep_cfg = cfg["separator"]
    sep_enabled = bool(sep_cfg["show"])
    sep_thick = _r(sep_cfg["thickness"] * sy) if sep_enabled else 0
    sep_gap = _r(sep_cfg["gap"] * sy) if sep_enabled else 0
    max_sep_total = max(0, container_h - 40)
    if sep_thick + 2 * sep_gap > max_sep_total:
        sep_gap = max(0, min(sep_gap, (max_sep_total - sep_thick) // 2))
        sep_thick = max(0, min(sep_thick, max_sep_total - 2 * sep_gap))

    avail_h = container_h - sep_thick - 2 * sep_gap
    top_h = max(20, min(avail_h - 20, _r(avail_h * cfg["splitRatio"] / 100.0)))
    bot_h = max(20, avail_h - top_h)

    top_y = container_top
    sep_y = top_y + top_h + sep_gap
    bot_y = sep_y + sep_thick + sep_gap

    cam_w = max(2, _r(out_w * cfg["camWidthPct"] / 100.0))
    game_w = max(2, _r(out_w * cfg["gameWidthPct"] / 100.0))
    cam_x = _align_x(cam_w, out_w, cfg["camAlign"])
    game_x = _align_x(game_w, out_w, cfg["gameAlign"])

    cam_style = {
        "radius": _r(cfg["camRadius"] * sx),
        "borderWidth": _r(cfg["camBorderWidth"] * sx),
        "borderColor": cfg["camBorderColor"],
    }
    game_style = {
        "radius": _r(cfg["gameRadius"] * sx),
        "borderWidth": _r(cfg["gameBorderWidth"] * sx),
        "borderColor": cfg["gameBorderColor"],
    }

    if cfg["order"] == "cam_top":
        cam_rect = {"x": cam_x, "y": top_y, "w": cam_w, "h": top_h, "role": "cam", "slot": "top",
                    **cam_style, "framing": copy.deepcopy(cfg["camFraming"])}
        game_rect = {"x": game_x, "y": bot_y, "w": game_w, "h": bot_h, "role": "game", "slot": "bottom",
                     **game_style, "framing": copy.deepcopy(cfg["gameFraming"])}
        top_panel, bottom_panel = cam_rect, game_rect
    else:
        game_rect = {"x": game_x, "y": top_y, "w": game_w, "h": top_h, "role": "game", "slot": "top",
                     **game_style, "framing": copy.deepcopy(cfg["gameFraming"])}
        cam_rect = {"x": cam_x, "y": bot_y, "w": cam_w, "h": bot_h, "role": "cam", "slot": "bottom",
                    **cam_style, "framing": copy.deepcopy(cfg["camFraming"])}
        top_panel, bottom_panel = game_rect, cam_rect

    # Clamp corner radius to half of the panel's shorter side
    for p in (cam_rect, game_rect):
        p["radius"] = max(0, min(p["radius"], min(p["w"], p["h"]) // 2))

    sep_visible = sep_enabled and sep_thick > 0 and sep_cfg["opacity"] > 0
    sep_w = max(2, _r(out_w * sep_cfg["widthPct"] / 100.0)) if sep_visible else 0
    sep_x = _r((out_w - sep_w) / 2.0) if sep_visible else 0
    sep_r = min(_r(sep_cfg["radius"] * sx), sep_thick // 2, sep_w // 2) if sep_visible else 0
    separator = {
        "show": sep_visible,
        "x": sep_x,
        "y": sep_y,
        "w": sep_w,
        "h": sep_thick if sep_visible else 0,
        "seamY": sep_y + sep_thick // 2,
        "color": sep_cfg["color"],
        "opacity": round(sep_cfg["opacity"] / 100.0, 4),
        "radius": max(0, sep_r),
        "style": sep_cfg["style"],
        "glowIntensity": sep_cfg["glowIntensity"],
        "gap": sep_gap,
    }

    # Default heading inside top black bar safe zone (y ~ 80-250 on 1080p) when there's room
    if out_top_bar >= _r(140 * sy):
        hook_y = max(_r(85 * sy), min(_r(250 * sy), _r(out_top_bar * 0.54)))
    else:
        hook_y = max(_r(100 * sy), _r(out_h * 0.11))
    cap_y = sep_y + sep_thick // 2

    return {
        "config": cfg,
        "refW": cw,
        "refH": ch,
        "outW": out_w,
        "outH": out_h,
        "topBarH": out_top_bar,
        "bottomBarH": out_bottom_bar,
        "totalBarSpace": base_top + base_bottom,
        "shiftPx": shift,
        "container": {"x": 0, "y": container_top, "w": out_w, "h": container_h},
        "cam": cam_rect,
        "game": game_rect,
        "topPanel": top_panel,
        "bottomPanel": bottom_panel,
        "separator": separator,
        "hookY": hook_y,
        "capY": cap_y,
    }


def compute_panel_scale_crop(src_w: int, src_h: int, dst_w: int, dst_h: int, framing: dict) -> dict:
    """Compute aspect-fill scale + zoom + clamped pan crop for FFmpeg.

    Guarantees scaledW >= dst_w, scaledH >= dst_h, and crop coordinates stay strictly inside
    the scaled bounds so the video can never detach from its panel bounds at extreme zoom/pan.
    """
    src_w = max(2, int(src_w))
    src_h = max(2, int(src_h))
    dst_w = max(2, int(dst_w))
    dst_h = max(2, int(dst_h))
    zoom = max(100, min(250, int(round(float((framing or {}).get("zoom", 100)))))) / 100.0
    pan_x = max(-50, min(50, int(round(float((framing or {}).get("panX", 0))))))
    pan_y = max(-50, min(50, int(round(float((framing or {}).get("panY", 0))))))

    base_scale = max(dst_w / float(src_w), dst_h / float(src_h))
    scale = base_scale * zoom
    scaled_w = max(dst_w, int(math.ceil(src_w * scale)))
    scaled_h = max(dst_h, int(math.ceil(src_h * scale)))

    max_pan_x = max(0, scaled_w - dst_w)
    max_pan_y = max(0, scaled_h - dst_h)
    crop_x = max(0, min(max_pan_x, int(round((0.5 + pan_x / 100.0) * max_pan_x))))
    crop_y = max(0, min(max_pan_y, int(round((0.5 + pan_y / 100.0) * max_pan_y))))

    return {
        "scaledW": scaled_w,
        "scaledH": scaled_h,
        "cropX": crop_x,
        "cropY": crop_y,
        "dstW": dst_w,
        "dstH": dst_h,
    }