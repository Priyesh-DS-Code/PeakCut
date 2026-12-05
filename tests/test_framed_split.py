"""4:5 Split Bar (framed_split) layout: exact default geometry, clamping, sanitization, FFmpeg export
parity (including Active Frame Only, 0% bars, 0 px separator, independent widths, swapped panels,
blurred background fill, extreme zoom/pan clamping, even output dimensions), and backward compatibility."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-fs-")
os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")

from studio import framed_split  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


# 1. Exact default geometry at 1080x1920
g = framed_split.compute_framed_split_geometry(None)
check("default output is 1080x1920", (g["outW"], g["outH"]) == (1080, 1920), str(g))
check("default active container is 1080x1350 centered at y=285",
      (g["container"]["x"], g["container"]["y"], g["container"]["w"], g["container"]["h"]) == (0, 285, 1080, 1350),
      str(g["container"]))
check("default top & bottom bars are 285 px each", (g["topBarH"], g["bottomBarH"]) == (285, 285))
check("default top facecam panel is 1080x671 at y=285",
      (g["cam"]["x"], g["cam"]["y"], g["cam"]["w"], g["cam"]["h"]) == (0, 285, 1080, 671), str(g["cam"]))
check("default separator is 1080x8 at y=956..964, pure white, flat, sharp",
      (g["separator"]["show"], g["separator"]["x"], g["separator"]["y"], g["separator"]["w"], g["separator"]["h"],
       g["separator"]["color"], g["separator"]["opacity"], g["separator"]["radius"], g["separator"]["style"])
      == (True, 0, 956, 1080, 8, "FFFFFF", 1.0, 0, "flat"), str(g["separator"]))
check("default bottom gameplay panel is 1080x671 at y=964",
      (g["game"]["x"], g["game"]["y"], g["game"]["w"], g["game"]["h"]) == (0, 964, 1080, 671), str(g["game"]))
check("default heading sits inside top black bar safe zone (80..250)", 80 <= g["hookY"] <= 250, str(g["hookY"]))

# 2. Aspect presets & Active Frame Only mode
g_act = framed_split.compute_framed_split_geometry({"exportCanvasMode": "active"})
check("Active Frame Only 4:5 outputs 1080x1350 with 0 bars",
      (g_act["outW"], g_act["outH"], g_act["topBarH"], g_act["bottomBarH"], g_act["cam"]["y"], g_act["separator"]["y"])
      == (1080, 1350, 0, 0, 0, 671), str(g_act))

g_sq = framed_split.compute_framed_split_geometry({"topBarPct": 21.875, "bottomBarPct": 21.875, "exportCanvasMode": "active"})
check("1:1 square active frame outputs 1080x1080", (g_sq["outW"], g_sq["outH"], g_sq["config"]["aspectPreset"]) == (1080, 1080, "1:1"))

g_odd_act = framed_split.compute_framed_split_geometry({"linkBars": False, "topBarPct": 11.1, "bottomBarPct": 14.3, "exportCanvasMode": "active"})
check("odd custom bar heights still yield even Active Frame Only output dimensions",
      g_odd_act["outW"] % 2 == 0 and g_odd_act["outH"] % 2 == 0, f"{g_odd_act['outW']}x{g_odd_act['outH']}")

# 3. Edge cases: 0% bars, 0 px separator, separator OFF, swapped panels, independent widths + alignments, vertical offset
g_zero = framed_split.compute_framed_split_geometry({"topBarPct": 0, "bottomBarPct": 0, "separator": {"show": False, "gap": 16}})
check("0% bars + separator OFF joins panels flush across 1920 px",
      (g_zero["topBarH"], g_zero["bottomBarH"], g_zero["separator"]["show"], g_zero["cam"]["h"], g_zero["game"]["y"], g_zero["game"]["h"])
      == (0, 0, False, 960, 960, 960), str(g_zero))

g_0px = framed_split.compute_framed_split_geometry({"separator": {"show": True, "thickness": 0, "gap": 0}})
check("0 px separator hides bar and joins panels flush",
      not g_0px["separator"]["show"] and g_0px["cam"]["y"] + g_0px["cam"]["h"] == g_0px["game"]["y"])

g_swap = framed_split.compute_framed_split_geometry({
    "order": "game_top", "splitRatio": 40, "linkWidths": False,
    "camWidthPct": 60, "camAlign": "right", "gameWidthPct": 80, "gameAlign": "left",
})
check("swapped panels put gameplay on top at left and cam on bottom at right",
      g_swap["game"]["y"] < g_swap["cam"]["y"] and g_swap["game"]["x"] == 0 and g_swap["game"]["w"] == 864
      and g_swap["cam"]["w"] == 648 and g_swap["cam"]["x"] == 1080 - 648, str((g_swap["game"], g_swap["cam"])))

g_shift_up = framed_split.compute_framed_split_geometry({"verticalOffsetPct": -100})
g_shift_dn = framed_split.compute_framed_split_geometry({"verticalOffsetPct": 100})
check("vertical shift clamps flush to top and bottom without clipping",
      g_shift_up["container"]["y"] == 0 and g_shift_dn["container"]["y"] + g_shift_dn["container"]["h"] == 1920)

# 4. Extreme zoom/pan clamping
for z in (50, 100, 150, 250, 999):
    for px in (-100, -50, 0, 50, 100):
        for py in (-100, -50, 0, 50, 100):
            sc = framed_split.compute_panel_scale_crop(1920, 1080, 1080, 671, {"zoom": z, "panX": px, "panY": py})
            ok = (sc["scaledW"] >= sc["dstW"] and sc["scaledH"] >= sc["dstH"]
                  and 0 <= sc["cropX"] <= sc["scaledW"] - sc["dstW"]
                  and 0 <= sc["cropY"] <= sc["scaledH"] - sc["dstH"])
            if not ok:
                check(f"clamped framing z={z} px={px} py={py}", False, str(sc))
                break
        else:
            continue
        break
    else:
        continue
    break
else:
    check("extreme zoom/pan always stays strictly inside panel bounds", True)

# 5. Sanitization of malformed/untrusted inputs
dirty = framed_split.clean_config({
    "topBarPct": 999, "bottomBarPct": -20, "linkBars": False, "barBgColor": "not-a-color;rm",
    "barBgType": "evil", "exportCanvasMode": "weird", "splitRatio": 5, "order": "bogus",
    "camWidthPct": 10, "camRadius": 999, "camBorderWidth": 99,
    "separator": {"thickness": 999, "widthPct": 1, "color": "ZZZZZZ", "opacity": 200, "radius": 99, "style": "x", "gap": 99},
    "camFraming": {"zoom": 500, "panX": -999, "panY": 999},
})
check("malformed inputs are strictly clamped and sanitized",
      dirty["topBarPct"] == 35.0 and dirty["bottomBarPct"] == 0.0 and dirty["barBgColor"] == "000000"
      and dirty["barBgType"] == "solid" and dirty["splitRatio"] == 20.0 and dirty["camWidthPct"] == 40
      and dirty["camRadius"] == 48 and dirty["camBorderWidth"] == 16
      and dirty["separator"]["thickness"] == 40 and dirty["separator"]["color"] == "FFFFFF"
      and dirty["camFraming"] == {"zoom": 250, "panX": -50, "panY": 50}, str(dirty))

# 6. Full template + render pipeline tests (when optional runtime deps like numpy/PIL are available)
try:
    from studio import render, templates
    has_full_env = True
except ImportError:
    has_full_env = False

if has_full_env:
    t = templates.get("b-framed-split")
    check("built-in 4:5 Split Bar template exists", t is not None and t["look"]["layout"] == "framed_split")
    check("existing templates remain backward compatible without framedSplitConfig",
          templates.clean_look({"layout": "blur"})["layout"] == "blur" and "framedSplitConfig" not in templates.clean_look({"layout": "blur"}))
    check("clean_look auto-populates framedSplitConfig for framed_split",
          isinstance(templates.clean_look({"layout": "framed_split"}).get("framedSplitConfig"), dict))

    vid = Path(os.environ["PEAKCUT_DATA"]) / "src.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=1.5:r=30",
                    "-f", "lavfi", "-i", "sine=d=1.5", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(vid)], check=True)
    render.install_fonts()
    out = Path(os.environ["PEAKCUT_DATA"]) / "out"
    words = [{"w": "hello", "s": 0.1, "e": 0.5}, {"w": "world", "s": 0.6, "e": 1.0}]

    def probe_wh(p):
        s = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                     "-show_entries", "stream=width,height", "-of", "csv=p=0", str(p)], text=True).strip()
        w, h = s.split(",")
        return int(w), int(h)

    # Default 4:5 on 9:16
    lk1 = templates.clean_look({"layout": "framed_split", "cam_src": {"x": 0.02, "y": 0.05, "w": 0.25, "h": 0.3}})
    render.render_clip(vid, out, "fs_def", {"start": 0, "end": 1, "hook": "Test hook", "look": lk1}, words, 1280, 720)
    check("renders default 4:5 Split Bar at 1080x1920", probe_wh(out / "fs_def.mp4") == (1080, 1920))

    # Active Frame Only 4:5 -> 1080x1350
    lk2 = templates.clean_look({"layout": "framed_split", "framedSplitConfig": {"exportCanvasMode": "active"}})
    render.render_clip(vid, out, "fs_act", {"start": 0, "end": 1, "hook": "Active only", "look": lk2}, words, 1280, 720)
    check("renders Active Frame Only 4:5 at 1080x1350", probe_wh(out / "fs_act.mp4") == (1080, 1350))
    check("Active Frame Only ASS uses PlayResY: 1350", "PlayResY: 1350" in (out / "fs_act.ass").read_text(encoding="utf-8"))

    # Blurred background + independent widths + rounded corners + borders + glow separator + zoom/pan + swapped
    lk3 = templates.clean_look({
        "layout": "framed_split",
        "framedSplitConfig": {
            "barBgType": "blur", "barBlurStrength": 24, "order": "game_top", "splitRatio": 42,
            "linkWidths": False, "camWidthPct": 72, "camAlign": "right", "gameWidthPct": 88, "gameAlign": "left",
            "linkPanelStyle": False, "camRadius": 24, "camBorderWidth": 4, "camBorderColor": "FF8B33",
            "gameRadius": 12, "gameBorderWidth": 2, "gameBorderColor": "FFFFFF",
            "separator": {"show": True, "thickness": 10, "widthPct": 70, "color": "38BDF8", "opacity": 90, "radius": 5, "style": "glow", "glowIntensity": 75, "gap": 8},
            "camFraming": {"zoom": 140, "panX": -25, "panY": 20},
            "gameFraming": {"zoom": 115, "panX": 30, "panY": -10},
        },
    })
    render.render_clip(vid, out, "fs_custom", {"start": 0, "end": 1, "hook": "Custom", "look": lk3}, words, 1280, 720)
    check("renders heavily customized 4:5 Split Bar cleanly", probe_wh(out / "fs_custom.mp4") == (1080, 1920))

print("\nALL PASS" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)