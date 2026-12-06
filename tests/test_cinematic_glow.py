"""Cinematic Glow (AE Deep Glow + Word-Wave) caption effect tests:
defaults, config clamping, template CRUD & zero pollution on legacy styles,
keyword highlighting (OFF / Auto / Custom / Auto+Custom / multi-word / glow modes / boosts),
multi-line splitting (1 / 2 / 3 / auto x pyramid / balanced / pause / width),
shadow distance + angle geometry, glow intensity 0% / 100% / 180% double-pass,
timing safety (40 ms fast / 600 ms slow / ultra-short words / 1-word phrases / all 5 exit styles),
ASS escaping & non-Latin fallback, Python-JS syntax/parity, and real FFmpeg libass/MP4 export
(including combined 4:5 Split Bar + Cinematic Glow)."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-cg-")
os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")

from studio import cinematic_glow  # noqa: E402

# Detect full runtime environment vs minimal stdlib sandbox (for CI/containers without numpy/PIL/sqlalchemy)
HAS_FULL_ENV = True
for _dep in ("PIL", "numpy", "sqlalchemy"):
    try:
        __import__(_dep)
    except ImportError:
        HAS_FULL_ENV = False
        break

if not HAS_FULL_ENV:
    # Provide lightweight stubs ONLY for third-party deps so studio.templates & studio.render.build_ass
    # can still be exercised in full and verified against real FFmpeg libass!
    if "PIL" not in sys.modules:
        pil_mod = types.ModuleType("PIL")
        img_mod = types.ModuleType("PIL.Image")
        draw_mod = types.ModuleType("PIL.ImageDraw")
        font_mod = types.ModuleType("PIL.ImageFont")
        filt_mod = types.ModuleType("PIL.ImageFilter")

        class _StubFont:
            def __init__(self, size):
                self.size = size

            def getmetrics(self):
                return (int(self.size * 0.8), int(self.size * 0.2))

            def getlength(self, s):
                return float(len(s) * self.size * 0.58)

            def getbbox(self, s):
                return (0, int(self.size * 0.12), int(self.getlength(s)), int(self.size * 0.85))

        font_mod.truetype = lambda path, size: _StubFont(size)
        pil_mod.Image = img_mod
        pil_mod.ImageDraw = draw_mod
        pil_mod.ImageFont = font_mod
        pil_mod.ImageFilter = filt_mod
        sys.modules["PIL"] = pil_mod
        sys.modules["PIL.Image"] = img_mod
        sys.modules["PIL.ImageDraw"] = draw_mod
        sys.modules["PIL.ImageFont"] = font_mod
        sys.modules["PIL.ImageFilter"] = filt_mod

    if "numpy" not in sys.modules:
        sys.modules["numpy"] = types.ModuleType("numpy")

    if "studio.media" not in sys.modules:
        media_stub = types.ModuleType("studio.media")
        media_stub.NO_WINDOW = 0
        media_stub.run = None
        sys.modules["studio.media"] = media_stub

    if "studio.split" not in sys.modules:
        split_stub = types.ModuleType("studio.split")
        sys.modules["studio.split"] = split_stub

    if "studio.db" not in sys.modules:
        db_stub = types.ModuleType("studio.db")
        db_stub.templates = None
        db_stub.users = None
        db_stub.engine = None
        sys.modules["studio.db"] = db_stub
    if "sqlalchemy" not in sys.modules:
        sa_stub = types.ModuleType("sqlalchemy")
        sa_stub.and_ = lambda *a: a
        sa_stub.delete = lambda *a: None
        sa_stub.insert = lambda *a: None
        sa_stub.select = lambda *a: None
        sa_stub.update = lambda *a: None
        sys.modules["sqlalchemy"] = sa_stub

from studio import render, templates  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def parse_dialogue_lines(ass_text):
    rows = []
    for ln in ass_text.splitlines():
        if not ln.startswith("Dialogue: "):
            continue
        parts = ln[10:].split(",", 9)
        if len(parts) < 10:
            continue
        rows.append({
            "layer": int(parts[0]),
            "start": parts[1],
            "end": parts[2],
            "style": parts[3],
            "text": parts[9],
            "raw": ln,
        })
    return rows


def check_all_t_tags_valid(ass_text):
    bad = []
    for m in re.finditer(r"\\t\(([^,)]+),([^,)]+)", ass_text):
        t0, t1 = int(m.group(1)), int(m.group(2))
        if t0 < 0 or t1 <= t0:
            bad.append((t0, t1, m.group(0)))
    return bad


# ---------------------------------------------------------------------------
# 1. Defaults, font verification, and config sanitization
# ---------------------------------------------------------------------------
def_cfg = cinematic_glow.default_config()
def_cap = cinematic_glow.default_cap()

font_path = Path("studio/fonts") / render.FONT_FILES[def_cap["font"]]
check("default font exists in studio/fonts", font_path.is_file(), str(font_path))
check("default font is Poppins ExtraBold", def_cap["font"] == "Poppins ExtraBold", def_cap["font"])
check("default preset look matches AE Deep Glow spec",
      (def_cap["anim"], def_cap["size"], def_cap["upper"], def_cap["outline"], def_cap["per"], def_cap["y"], def_cap["color"])
      == ("cinematic_glow", 62, True, 0, 6, 50, "FFFFFF"), str(def_cap))
check("default glow/shadow/timing/line/keyword settings match spec",
      (def_cfg["glowColor"], def_cfg["glowIntensity"], def_cfg["glowOpacity"],
       def_cfg["innerGlowIntensity"], def_cfg["innerGlowRadius"],
       def_cfg["outerBloomIntensity"], def_cfg["outerBloomRadius"], def_cfg["glowThreshold"],
       def_cfg["shadowColor"], def_cfg["shadowOpacity"], def_cfg["shadowBlur"],
       def_cfg["shadowDistance"], def_cfg["shadowAngle"],
       def_cfg["appearMs"], def_cfg["disappearMs"], def_cfg["exitStyle"], def_cfg["waveOverlap"],
       def_cfg["easing"], def_cfg["microBlur"], def_cfg["verticalDrift"],
       def_cfg["breathingScale"], def_cfg["breathingStrength"],
       def_cfg["keywordHighlight"], def_cfg["keywordColor"], def_cfg["keywordMatchGlow"],
       def_cfg["lineCount"], def_cfg["lineSplitStyle"], def_cfg["lineHeight"], def_cfg["maxWords"],
       def_cfg["letterSpacing"], def_cfg["italicMode"], def_cfg["outline"])
      == ("FFFFFF", 100, 100, 72, 6.0, 38, 30.0, 60,
          "000000", 52, 18.0, 0.0, 90,
          160, 420, "ghost_wave", 55,
          "ease_in_out", 2.5, 0,
          True, 2.0,
          False, "22C55E", True,
          "2", "pyramid", 1.3, 6,
          6.0, "upright", 0.0), str(def_cfg))

dirty = cinematic_glow.clean_config({
    "glowColor": "#ab12cd",
    "glowIntensity": 999,
    "glowOpacity": -20,
    "innerGlowRadius": 99,
    "outerBloomRadius": -5,
    "glowThreshold": 120,
    "shadowColor": "nothex",
    "shadowDistance": 100,
    "shadowAngle": 450,
    "appearMs": 5,
    "disappearMs": 5000,
    "exitStyle": "bogus",
    "easing": "bogus",
    "microBlur": 99,
    "verticalDrift": -99,
    "breathingStrength": 25,
    "keywordHighlight": "yes",
    "keywordMode": "invalid",
    "keywordDensity": "max",
    "keywordGlowBoost": 500,
    "keywordScaleBoost": 50,
    "lineCount": "9",
    "lineSplitStyle": "bogus",
    "lineHeight": 5.0,
    "maxWords": 42,
    "coreOpacity": 10,
    "letterSpacing": 99,
    "italicMode": "nope",
    "outline": 99,
})
check("clean_config clamps out-of-range values safely",
      (dirty["glowColor"], dirty["glowIntensity"], dirty["glowOpacity"], dirty["innerGlowRadius"],
       dirty["outerBloomRadius"], dirty["glowThreshold"], dirty["shadowColor"], dirty["shadowDistance"],
       dirty["shadowAngle"], dirty["appearMs"], dirty["disappearMs"], dirty["exitStyle"],
       dirty["easing"], dirty["microBlur"], dirty["verticalDrift"], dirty["breathingStrength"],
       dirty["keywordMode"], dirty["keywordDensity"], dirty["keywordGlowBoost"], dirty["keywordScaleBoost"],
       dirty["lineCount"], dirty["lineSplitStyle"], dirty["lineHeight"], dirty["maxWords"],
       dirty["coreOpacity"], dirty["letterSpacing"], dirty["italicMode"], dirty["outline"])
      == ("AB12CD", 200, 0, 25.0,
          0.0, 85, "000000", 30.0,
          360, 40, 1000, "ghost_wave",
          "ease_in_out", 10.0, -20, 6.0,
          "auto", "medium", 150, 100,
          "2", "pyramid", 1.8, 10,
          50, 24.0, "upright", 6.0), str(dirty))

# ---------------------------------------------------------------------------
# 2. Templates integration & zero pollution on existing styles
# ---------------------------------------------------------------------------
check("ANIMS registers Glow Wave as cinematic_glow",
      templates.ANIMS.get("cinematic_glow") == "Glow Wave", str(templates.ANIMS))
check("BUILTIN includes Cinematic Glow preset",
      any(t["id"] == "b-cinematic-glow" and t["name"] == "Cinematic Glow" for t in templates.BUILTIN))
check("BUILTIN preserves Neon Bloom and 4:5 Split Bar untouched",
      any(t["id"] == "b-neon" and t["look"]["cap"]["anim"] == "neon" for t in templates.BUILTIN)
      and any(t["id"] == "b-framed-split" and t["look"]["layout"] == "framed_split" for t in templates.BUILTIN))

legacy_clean = templates.clean_look({"layout": "blur", "cap": {"anim": "pop", "size": 128, "per": 3}})
check("legacy pop look has no cinematicGlow key pollution", "cinematicGlow" not in legacy_clean["cap"])
neon_clean = templates.clean_look({"layout": "crop", "cap": {"anim": "neon", "size": 124, "per": 4}})
check("legacy neon look has no cinematicGlow key pollution", "cinematicGlow" not in neon_clean["cap"])

cg_look_in = {
    "layout": "framed_split",
    "cap": {
        **cinematic_glow.default_cap(),
        "size": 58,
        "cinematicGlow": {
            **cinematic_glow.default_config(),
            "glowColor": "#38BDF8",
            "glowIntensity": 145,
            "keywordHighlight": True,
            "keywordMode": "auto_custom",
            "customKeywords": "win everything, clutch",
            "lineCount": "3",
            "maxWords": 8,
            "shadowDistance": 12,
            "shadowAngle": 135,
        },
    },
}
cg_cleaned = templates.clean_look(cg_look_in)
check("clean_look preserves nested cinematicGlow + size=58 + per=8 + framed_split",
      cg_cleaned["layout"] == "framed_split"
      and cg_cleaned["cap"]["anim"] == "cinematic_glow"
      and cg_cleaned["cap"]["size"] == 58
      and cg_cleaned["cap"]["per"] == 8
      and cg_cleaned["cap"]["cinematicGlow"]["glowColor"] == "38BDF8"
      and cg_cleaned["cap"]["cinematicGlow"]["glowIntensity"] == 145
      and cg_cleaned["cap"]["cinematicGlow"]["keywordHighlight"] is True
      and cg_cleaned["cap"]["cinematicGlow"]["customKeywords"] == "win everything, clutch"
      and cg_cleaned["cap"]["cinematicGlow"]["lineCount"] == "3"
      and cg_cleaned["cap"]["cinematicGlow"]["shadowDistance"] == 12.0
      and cg_cleaned["cap"]["cinematicGlow"]["shadowAngle"] == 135,
      str(cg_cleaned))

# 2b. Alias normalization, snake_case hydration & template ID length preservation (no 12-char truncation)
for raw_alias in ("glow_wave", "glow-wave", "glowWave", "Glow Wave", "cinematic-glow", "Cinematic Glow"):
    alias_clean = templates.clean_look({"cap": {"anim": raw_alias}})
    check(f"clean_look normalizes alias {raw_alias!r} to 'cinematic_glow'",
          alias_clean["cap"]["anim"] == "cinematic_glow" and "cinematicGlow" in alias_clean["cap"],
          str(alias_clean["cap"]))

snake_clean = templates.clean_look({
    "layout": "framed_split",
    "cap": {
        "anim": "glow-wave",
        "pos_x": 42.5,
        "pos_y": 53.0,
        "cinematic_glow": {
            "glow_color": "#22c55e",
            "glow_intensity": 135,
            "keyword_highlight": True,
            "keyword_color": "#facc15",
            "line_count": "2",
            "shadow_opacity": 70,
        },
    },
})
check("clean_look hydrates snake_case cinematic_glow & pos_x/pos_y into canonical keys",
      snake_clean["cap"]["anim"] == "cinematic_glow"
      and snake_clean["cap"]["x"] == 42.5
      and snake_clean["cap"]["y"] == 53.0
      and snake_clean["cap"]["cinematicGlow"]["glowColor"] == "22C55E"
      and snake_clean["cap"]["cinematicGlow"]["glowIntensity"] == 135
      and snake_clean["cap"]["cinematicGlow"]["keywordHighlight"] is True
      and snake_clean["cap"]["cinematicGlow"]["keywordColor"] == "FACC15"
      and snake_clean["cap"]["cinematicGlow"]["lineCount"] == "2"
      and snake_clean["cap"]["cinematicGlow"]["shadowOpacity"] == 70,
      str(snake_clean["cap"]))

jobs_src = Path("studio/jobs.py").read_text(encoding="utf-8")
creators_src = Path("studio/creators.py").read_text(encoding="utf-8")
render_src = Path("studio/render.py").read_text(encoding="utf-8")
check("studio/jobs.py and studio/creators.py do not truncate b-cinematic-glow / b-framed-split to 12 chars",
      '[:12]' not in jobs_src
      and 'changes["template"])[:32]' in jobs_src
      and 'str(v)[:32]' in jobs_src
      and 'str(v)[:32]' in creators_src)
check("studio/render.py burns ASS subtitles strictly AFTER framed_split and logo overlays",
      render_src.find("overlay={lx}:{ly}") < render_src.find("ass={name}.ass:fontsdir=f[v1]"))

if HAS_FULL_ENV:
    from studio import ctx; ctx._uid.set("0000000000000000"); saved = templates.add({"name": "My Cinematic Test", "look": cg_look_in})
    reloaded = templates.get(saved["id"])
    check("DB template CRUD round-trips Cinematic Glow style",
          reloaded is not None and reloaded["look"]["cap"]["cinematicGlow"]["glowColor"] == "38BDF8")
    templates.drop(saved["id"])

# ---------------------------------------------------------------------------
# 3. Keyword Highlighting: OFF / Auto / Custom / Auto+Custom / multi-word
# ---------------------------------------------------------------------------
sample_words = [
    {"w": "That", "s": 0.0, "e": 0.2},
    {"w": "was", "s": 0.2, "e": 0.4},
    {"w": "insane", "s": 0.4, "e": 0.8},
    {"w": "we", "s": 0.8, "e": 1.0},
    {"w": "win", "s": 1.0, "e": 1.3},
    {"w": "everything!", "s": 1.3, "e": 1.7},
]
check("keyword OFF selects nothing",
      cinematic_glow.select_keywords(sample_words, {"keywordHighlight": False}) == set())

auto_lo = cinematic_glow.select_keywords(sample_words, {"keywordHighlight": True, "keywordMode": "auto", "keywordDensity": "low"})
auto_md = cinematic_glow.select_keywords(sample_words, {"keywordHighlight": True, "keywordMode": "auto", "keywordDensity": "medium"})
auto_hi = cinematic_glow.select_keywords(sample_words, {"keywordHighlight": True, "keywordMode": "auto", "keywordDensity": "high"})
check("keyword Auto skips stop words ('That', 'was', 'we') and catches punch words",
      0 not in auto_md and 1 not in auto_md and 3 not in auto_md and len(auto_md) >= 1 and (2 in auto_md or 4 in auto_md or 5 in auto_md),
      f"lo={auto_lo} md={auto_md} hi={auto_hi}")
check("keyword Auto density scales monotonically (low <= medium <= high)",
      len(auto_lo) <= len(auto_md) <= len(auto_hi), f"{len(auto_lo)} <= {len(auto_md)} <= {len(auto_hi)}")

custom_only = cinematic_glow.select_keywords(sample_words, {
    "keywordHighlight": True, "keywordMode": "custom", "customKeywords": "WIN EVERYTHING, insane"
})
check("keyword Custom Only matches case-insensitive single words & multi-word phrases (stripping punctuation)",
      custom_only == {2, 4, 5}, str(custom_only))

custom_phrase_only = cinematic_glow.select_keywords(sample_words, {
    "keywordHighlight": True, "keywordMode": "custom", "customKeywords": "win everything"
})
check("keyword Custom Only multi-word phrase matches exact span {4, 5}",
      custom_phrase_only == {4, 5}, str(custom_phrase_only))

auto_plus = cinematic_glow.select_keywords(sample_words, {
    "keywordHighlight": True, "keywordMode": "auto_custom", "keywordDensity": "low", "customKeywords": "win everything"
})
check("keyword Auto + Custom combines custom phrase with auto detections",
      {4, 5}.issubset(auto_plus), str(auto_plus))

# 3b. Hinglish / Romanized Hindi keyword detection + guaranteed fallback
hinglish_words = [
    {"w": "BOHOT", "s": 0.10, "e": 0.45},
    {"w": "ACCHI", "s": 0.48, "e": 0.90},
    {"w": "HAI", "s": 0.92, "e": 1.35},
]
hinglish_kw = cinematic_glow.select_keywords(hinglish_words, {
    "keywordHighlight": True, "keywordMode": "auto", "keywordDensity": "medium",
})
check("Hinglish 'BOHOT ACCHI HAI' skips filler 'HAI' and highlights substantive word(s)",
      2 not in hinglish_kw and len(hinglish_kw) >= 1 and hinglish_kw.issubset({0, 1}),
      str(hinglish_kw))

filler_only_words = [
    {"w": "YEH", "s": 0.1, "e": 0.3},
    {"w": "TOH", "s": 0.35, "e": 0.6},
    {"w": "HAI", "s": 0.65, "e": 0.9},
]
filler_kw = cinematic_glow.select_keywords(filler_only_words, {
    "keywordHighlight": True, "keywordMode": "auto", "keywordDensity": "low",
})
check("All-filler phrase 'YEH TOH HAI' uses guaranteed fallback (never 0 highlights on 2+ words)",
      len(filler_kw) == 1, str(filler_kw))

hinglish_lines = cinematic_glow.split_lines(hinglish_words, [140.0, 130.0, 80.0], 24.0, 780.0, "2", "pyramid")
check("Hinglish 3-word 'BOHOT ACCHI HAI' actively splits into 2 lines (BOHOT / ACCHI HAI)",
      hinglish_lines == [[0], [1, 2]], str(hinglish_lines))

# ---------------------------------------------------------------------------
# 4. Line Count & Line Split Styles (1 / 2 / 3 / auto x pyramid / balanced / pause / width)
# ---------------------------------------------------------------------------
six_words = [{"w": w} for w in ["YOU", "KNOW", "I", "NEVER", "BACK", "DOWN"]]
six_ws = [110.0, 140.0, 40.0, 145.0, 120.0, 140.0]
eight_words = [{"w": w} for w in ["YOU", "KNOW", "THAT,", "AND", "WE", "STILL", "WIN", "EVERYTHING"]]
eight_ws = [110.0, 140.0, 130.0, 100.0, 80.0, 130.0, 100.0, 260.0]

l1 = cinematic_glow.split_lines(six_words, six_ws, 24.0, 780.0, "1", "pyramid")
check("lineCount='1' keeps all words on 1 line", len(l1) == 1 and l1[0] == [0, 1, 2, 3, 4, 5], str(l1))

l2_pyr = cinematic_glow.split_lines(six_words, six_ws, 24.0, 780.0, "2", "pyramid")
l2_top_w = sum(six_ws[i] for i in l2_pyr[0]) + 24.0 * max(0, len(l2_pyr[0]) - 1)
l2_bot_w = sum(six_ws[i] for i in l2_pyr[1]) + 24.0 * max(0, len(l2_pyr[1]) - 1)
check("lineCount='2' + pyramid actively splits into 2 lines with top shorter than bottom",
      len(l2_pyr) == 2 and l2_top_w < l2_bot_w, f"{l2_pyr} top={l2_top_w} bot={l2_bot_w}")

l2_bal = cinematic_glow.split_lines(six_words, six_ws, 24.0, 780.0, "2", "balanced")
check("lineCount='2' + balanced splits into 2 roughly balanced lines",
      len(l2_bal) == 2 and abs(len(l2_bal[0]) - len(l2_bal[1])) <= 2, str(l2_bal))

l2_pause = cinematic_glow.split_lines(eight_words, eight_ws, 24.0, 780.0, "2", "pause")
check("lineCount='2' + pause breaks at comma / clause boundary ('THAT,' | 'AND ...')",
      len(l2_pause) == 2 and l2_pause[0][-1] == 2 and l2_pause[1][0] == 3, str(l2_pause))

l3_pyr = cinematic_glow.split_lines(eight_words, eight_ws, 24.0, 780.0, "3", "pyramid")
check("lineCount='3' actively splits 8-word phrase into 3 lines",
      len(l3_pyr) == 3 and sum(len(x) for x in l3_pyr) == 8, str(l3_pyr))

l_auto_short = cinematic_glow.split_lines(six_words[:2], six_ws[:2], 24.0, 780.0, "auto", "pyramid")
l_auto_long = cinematic_glow.split_lines(eight_words, eight_ws, 24.0, 780.0, "auto", "pyramid")
check("lineCount='auto' keeps short phrase on 1 line and splits long phrase across multiple lines",
      len(l_auto_short) == 1 and len(l_auto_long) >= 2, f"short={l_auto_short} long={l_auto_long}")

# ---------------------------------------------------------------------------
# 5. Timing math & threshold invariants across extreme cases
# ---------------------------------------------------------------------------
for exit_style in ("ghost_wave", "simultaneous", "reverse_wave", "center_out", "hard_cut"):
    for appear_ms, dis_ms in [(40, 80), (160, 420), (600, 1000)]:
        for starts, dur in [
            ([0], 180),                                   # 1-word short phrase
            ([0, 50, 100, 150], 250),                     # ultra-short rapid words
            ([0, 280, 540, 860, 1180, 1500], 2200),       # normal 6-word phrase
        ]:
            ts = cinematic_glow.word_timings(starts, dur, {
                "appearMs": appear_ms,
                "disappearMs": dis_ms,
                "exitStyle": exit_style,
                "waveOverlap": 55,
                "glowThreshold": 60,
            })
            bad = []
            for t in ts:
                if t["a0"] < 0 or t["a1"] <= t["a0"]:
                    bad.append(("appear", t))
                if t["ga0"] < t["a0"] or t["ga1"] <= t["ga0"] or t["ga1"] > t["a1"] + 5:
                    bad.append(("glow_in", t))
                if t["has_exit"]:
                    if t["d0"] < t["a1"] or t["d1"] <= t["d0"]:
                        bad.append(("exit", t))
                    if t["gd0"] < t["d0"] or t["gd1"] <= t["gd0"] or t["gd1"] > t["d1"] + 5:
                        bad.append(("glow_out", t))
            check(f"timings valid ({exit_style}, {appear_ms}/{dis_ms}ms, n={len(starts)})", not bad, str(bad[:1]))

ts_def = cinematic_glow.word_timings([0, 300, 600], 2000, cinematic_glow.default_config())
core_exit_span = ts_def[0]["d1"] - ts_def[0]["d0"]
glow_exit_span = ts_def[0]["gd1"] - ts_def[0]["gd0"]
check("60% glow threshold extinguishes glow well before core finishes fading (~45%)",
      0.30 * core_exit_span <= glow_exit_span <= 0.55 * core_exit_span
      and ts_def[0]["ga0"] > ts_def[0]["a0"],
      f"core={core_exit_span}ms glow={glow_exit_span}ms ga0={ts_def[0]['ga0']} a0={ts_def[0]['a0']}")

# ---------------------------------------------------------------------------
# 6. ASS generation checks: layers, shadow geometry, glow 0/100/180%, keywords, escaping
# ---------------------------------------------------------------------------
clip_words = [
    {"w": "That", "s": 0.20, "e": 0.42},
    {"w": "moment", "s": 0.44, "e": 0.72},
    {"w": "changed", "s": 0.75, "e": 1.05},
    {"w": "our", "s": 1.08, "e": 1.25},
    {"w": "entire", "s": 1.28, "e": 1.62},
    {"w": "legacy!", "s": 1.65, "e": 2.05},
]
tmp = Path(tempfile.mkdtemp(prefix="pc-cg-ass-"))

def _make_ass(words, start, end, cap_dict, out_path):
    txt = render.build_ass(words, start, end, "", cap_dict, [], 180, 960, show_hook=False)
    out_path.write_text(txt, encoding="utf-8")
    return txt


# 6a. Default Cinematic Glow ASS + concise console verification log + libass border density
ass_def = tmp / "default.ass"
log_buf = io.StringIO()
with contextlib.redirect_stdout(log_buf):
    txt_def = _make_ass(clip_words, 0.0, 2.8, cinematic_glow.default_cap(), ass_def)
render_log = log_buf.getvalue()
check("build_ass prints concise [PeakCut] Caption render verification log",
      "[PeakCut] Caption render: anim=cinematic_glow " in render_log
      and "glow=100%" in render_log and "shadow=52%" in render_log and "pos=(50.0%,50.0%)" in render_log,
      render_log.strip())

dl_def = parse_dialogue_lines(txt_def)
layers_def = {r["layer"] for r in dl_def}
check("default Cinematic Glow emits 4 synchronized layers (0=shadow, 1=outer, 2=inner, 3=core)",
      layers_def == {0, 1, 2, 3} and len(dl_def) == 6 * 4, f"layers={layers_def} count={len(dl_def)}")
check("default ASS has zero invalid \\t intervals", not check_all_t_tags_valid(txt_def), str(check_all_t_tags_valid(txt_def)))
check("default ASS uses wide letter spacing \\fsp6.0, zero core outline \\bord0, and crisp settled \\blur0",
      "\\fsp6.0" in txt_def and "\\bord0" in txt_def and "\\blur0)" in txt_def)

def _layer_bord(rows, layer):
    row = next(r for r in rows if r["layer"] == layer)
    m = re.search(r"\\bord([\d.]+)", row["text"])
    return float(m.group(1)) if m else 0.0

sh_b, out_b, in_b = _layer_bord(dl_def, 0), _layer_bord(dl_def, 1), _layer_bord(dl_def, 2)
check("libass blur layers use proportional stroke borders to prevent blur washout",
      sh_b >= 6.0 and out_b >= 9.0 and in_b >= 2.5,
      f"sh_bord={sh_b} out_bord={out_b} in_bord={in_b}")

core_rows = [r for r in dl_def if r["layer"] == 3]
core_ys = sorted({round(float(re.search(r"\\pos\((-?[\d.]+),(-?[\d.]+)\)", r["text"]).group(2))) for r in core_rows})
check("default 6-word phrase splits across 2 pre-locked y rows", len(core_ys) == 2 and core_ys[1] > core_ys[0], str(core_ys))

# 6b. Glow Intensity 0% vs 100% vs 180% (including default outerBloomIntensity=38)
cap_g0 = {**cinematic_glow.default_cap(), "cinematicGlow": {**cinematic_glow.default_config(), "glowIntensity": 0}}
ass_g0 = tmp / "glow0.ass"
dl_g0 = parse_dialogue_lines(_make_ass(clip_words, 0.0, 2.8, cap_g0, ass_g0))
check("glowIntensity=0% emits NO glow layers (only layer 0 shadow + layer 3 core)",
      {r["layer"] for r in dl_g0} == {0, 3}, str({r["layer"] for r in dl_g0}))

cap_g180 = {**cinematic_glow.default_cap(), "cinematicGlow": {**cinematic_glow.default_config(), "glowIntensity": 180}}
ass_g180 = tmp / "glow180.ass"
dl_g180 = parse_dialogue_lines(_make_ass(clip_words, 0.0, 2.8, cap_g180, ass_g180))
inner_count_180 = sum(1 for r in dl_g180 if r["layer"] == 2)
outer_count_180 = sum(1 for r in dl_g180 if r["layer"] == 1)
check("glowIntensity=180% (even at default outerBloomIntensity=38) emits double-pass bloom layers",
      inner_count_180 == 12 and outer_count_180 == 12, f"outer={outer_count_180} inner={inner_count_180}")

# 6c. Shadow Distance 0 px vs 15 px + Angles (0, 90, 180, 270)
for ang, exp_dx, exp_dy in [(0, 15, 0), (90, 0, 15), (180, -15, 0), (270, 0, -15)]:
    cap_sh = {**cinematic_glow.default_cap(), "cinematicGlow": {**cinematic_glow.default_config(), "shadowDistance": 15, "shadowAngle": ang}}
    ass_sh = tmp / f"sh_{ang}.ass"
    rows = parse_dialogue_lines(_make_ass(clip_words[:2], 0.0, 2.0, cap_sh, ass_sh))
    s0 = [r for r in rows if r["layer"] == 0][0]
    c0 = [r for r in rows if r["layer"] == 3][0]
    sx, sy = map(float, re.search(r"\\pos\((-?[\d.]+),(-?[\d.]+)\)", s0["text"]).groups())
    cx, cy = map(float, re.search(r"\\pos\((-?[\d.]+),(-?[\d.]+)\)", c0["text"]).groups())
    check(f"shadow distance=15px angle={ang}deg offsets shadow by ({exp_dx},{exp_dy})",
          (round(sx - cx), round(sy - cy)) == (exp_dx, exp_dy), f"got ({sx - cx:.1f},{sy - cy:.1f})")

# 6d. Keyword Highlighting colors (Match Glow ON vs Custom Glow + Scale Boost)
cap_kw = {
    **cinematic_glow.default_cap(),
    "cinematicGlow": {
        **cinematic_glow.default_config(),
        "keywordHighlight": True,
        "keywordMode": "custom",
        "customKeywords": "entire legacy",
        "keywordColor": "22C55E",
        "keywordMatchGlow": True,
        "keywordScaleBoost": 110,
    },
}
ass_kw = tmp / "kw.ass"
txt_kw = _make_ass(clip_words, 0.0, 2.8, cap_kw, ass_kw)
check("keyword highlight writes green BGR &H5EC522& + 110% scale",
      "&H5EC522&" in txt_kw and "\\fscx110\\fscy110" in txt_kw)

cap_kw_cust = {
    **cinematic_glow.default_cap(),
    "cinematicGlow": {
        **cinematic_glow.default_config(),
        "keywordHighlight": True,
        "keywordMode": "custom",
        "customKeywords": "legacy",
        "keywordColor": "22C55E",
        "keywordMatchGlow": False,
        "keywordGlowMode": "custom",
        "keywordGlowColor": "FF4D6D",
    },
}
ass_kw_cust = tmp / "kw_cust.ass"
txt_kw_cust = _make_ass(clip_words, 0.0, 2.8, cap_kw_cust, ass_kw_cust)
check("keyword custom glow writes separate glow color &H6D4DFF& while keeping core &H5EC522&",
      "&H5EC522&" in txt_kw_cust and "&H6D4DFF&" in txt_kw_cust)

# 6e. Vertical drift (\move), italic (\fax-0.16), optional outline (\bord3.0), ASS special char sanitization
cap_fancy = {
    **cinematic_glow.default_cap(),
    "cinematicGlow": {
        **cinematic_glow.default_config(),
        "verticalDrift": 14,
        "italicMode": "italic",
        "outline": 3,
        "outlineColor": "0B1020",
        "exitStyle": "hard_cut",
    },
}
special_words = [{"w": "{boom}", "s": 0.1, "e": 0.4}, {"w": "a\\b", "s": 0.45, "e": 0.9}]
ass_fancy = tmp / "fancy.ass"
txt_fancy = _make_ass(special_words, 0.0, 1.5, cap_fancy, ass_fancy)
fancy_texts = [r["text"].split("}", 1)[1] for r in parse_dialogue_lines(txt_fancy)]
check("verticalDrift emits \\move, italic emits \\fax-0.16, outline emits \\bord3.0, special chars sanitized",
      "\\move(" in txt_fancy and "\\fax-0.16" in txt_fancy and "\\bord3.0" in txt_fancy
      and all("{" not in t and "}" not in t and "\\" not in t for t in fancy_texts)
      and not check_all_t_tags_valid(txt_fancy))

# 6f. Existing Neon Bloom ASS still generates cleanly (zero regression)
ass_neon = tmp / "neon.ass"
neon_tpl = next(t for t in templates.BUILTIN if t["id"] == "b-neon")
txt_neon = _make_ass(clip_words[:4], 0.0, 2.4, neon_tpl["look"]["cap"], ass_neon)
check("Neon Bloom ASS generation still works cleanly (zero regression)",
      len(parse_dialogue_lines(txt_neon)) >= 4)

# 6g. X-Axis and Y-Axis positioning: persistence (0..100%), clamping, and rigid 4-layer ASS anchor shift
xy_clean = templates.clean_look({"cap": {**cinematic_glow.default_cap(), "x": 22.5, "y": 97.5}})
xy_clamped = templates.clean_look({"cap": {**cinematic_glow.default_cap(), "x": -10, "y": 140}})
xy_legacy = templates.clean_look({"cap": {"anim": "pop", "y": 50}})
check("clean_look persists full 0..100% X/Y for Cinematic Glow, clamps out-of-range, and leaves legacy styles untouched",
      (xy_clean["cap"]["x"], xy_clean["cap"]["y"]) == (22.5, 97.5)
      and (xy_clamped["cap"]["x"], xy_clamped["cap"]["y"]) == (0.0, 100.0)
      and "x" not in xy_legacy["cap"],
      str((xy_clean["cap"].get("x"), xy_clean["cap"].get("y"), xy_clamped["cap"].get("x"), xy_clamped["cap"].get("y"))))

ass_shifted = tmp / "shifted.ass"
cap_shifted = {**cinematic_glow.default_cap(), "x": 25.0, "y": 12.5}
txt_shifted = render.build_ass(clip_words, 0.0, 2.8, "", cap_shifted, [], 180, round(1920 * 0.125), show_hook=False)
ass_shifted.write_text(txt_shifted, encoding="utf-8")
dl_shifted = parse_dialogue_lines(txt_shifted)

def _xy_list(rows):
    return [tuple(map(float, re.search(r"\\pos\((-?[\d.]+),(-?[\d.]+)\)", r["text"]).groups())) for r in rows]

base_xy = _xy_list(dl_def)
shift_xy = _xy_list(dl_shifted)
exp_dx = round(1080 * 0.25) - round(1080 * 0.50)   # -270 px
exp_dy = round(1920 * 0.125) - 960                 # -720 px
deltas_ok = (
    len(base_xy) == len(shift_xy)
    and all(abs((sx - bx) - exp_dx) <= 0.2 and abs((sy - by) - exp_dy) <= 0.2
            for (bx, by), (sx, sy) in zip(base_xy, shift_xy))
)
check("shifting X=25%, Y=12.5% moves ALL 4 ASS layers rigidly by (-270, -720) px without breaking line layout",
      deltas_ok, f"expected=({exp_dx},{exp_dy}) first_delta={(shift_xy[0][0]-base_xy[0][0], shift_xy[0][1]-base_xy[0][1])}")

# 6h. Non-Latin / script-font fallback preserves 4-layer Cinematic Glow (never flat static white text)
hi_words = [{"w": "नमस्ते", "s": 0.2, "e": 0.9}, {"w": "दुनिया", "s": 0.95, "e": 1.8}]
txt_hi = render.build_ass(hi_words, 0.0, 2.2, "", cinematic_glow.default_cap(), [], 180, 960, show_hook=False, script="hi")
dl_hi = parse_dialogue_lines(txt_hi)
check("Hindi script='hi' preserves 4-layer Cinematic Glow (layers 0,1,2,3)",
      {r["layer"] for r in dl_hi} == {0, 1, 2, 3} and not check_all_t_tags_valid(txt_hi),
      f"layers={{r['layer'] for r in dl_hi}}={ {r['layer'] for r in dl_hi} }")

cjk_words = [{"w": "HELLO", "s": 0.2, "e": 0.7}, {"w": "東京", "s": 0.8, "e": 1.6}]
txt_cjk = render.build_ass(cjk_words, 0.0, 2.2, "", cinematic_glow.default_cap(), [], 180, 960, show_hook=False)
dl_cjk = parse_dialogue_lines(txt_cjk)
check("Mixed non-Latin token preserves 4-layer Cinematic Glow (layers 0,1,2,3)",
      {r["layer"] for r in dl_cjk} == {0, 1, 2, 3} and not check_all_t_tags_valid(txt_cjk),
      f"layers={ {r['layer'] for r in dl_cjk} }")

# ---------------------------------------------------------------------------
# 7. JS syntax verification & Python-JS parity (via node)
# ---------------------------------------------------------------------------
html = Path("web/index.html").read_text(encoding="utf-8")
scripts = re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", html, flags=re.S)
check("web/index.html contains inline app script with Cinematic Glow preset & panel",
      len(scripts) >= 1 and '"Cinematic Glow"' in html and 'data-act="cgreset"' in html and "tplAnimCg" in html)
check("web/index.html registers Glow Wave in Animation row, renders visible initial thumbnails, and keeps captions above 4:5 Split Bar",
      'cinematic_glow: "Glow Wave"' in html
      and "const isStatic = o.group == null || !o.fromLoop;" in html
      and "fromLoop: true" in html
      and ".tp9-cap,.tp9-hook{z-index:4}" in html)

node_bin = shutil.which("node")
if node_bin:
    js_main = max(scripts, key=len)
    js_file = tmp / "app_check.js"
    js_file.write_text(js_main, encoding="utf-8")
    r_chk = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True)
    check("web/index.html JavaScript parses with zero syntax errors (node --check)",
          r_chk.returncode == 0, r_chk.stderr.strip())

    m_blk = re.search(
        r"(const CG_DEFAULT_FONT = .*?function cgWordTimings\(wordStartsMs, durMs, cfg\) \{.*?\n\})",
        js_main,
        flags=re.S,
    )
    if m_blk:
        harness = m_blk.group(1) + """
const out = {
  defCfg: defaultCinematicGlowConfig(),
  defCap: defaultCinematicGlowCap(),
  normAlias: cgNormAnim({anim: "glow-wave"}),
  snakeHydrated: cleanCinematicGlowConfig({glow_color: "#22c55e", line_count: "2", keyword_highlight: true}),
  kwAuto: [...cgSelectKeywords(INPUT.words, {keywordHighlight: true, keywordMode: "auto", keywordDensity: "medium"})].sort((a,b)=>a-b),
  kwCustom: [...cgSelectKeywords(INPUT.words, {keywordHighlight: true, keywordMode: "custom", customKeywords: "WIN EVERYTHING, insane"})].sort((a,b)=>a-b),
  kwHinglish: [...cgSelectKeywords(INPUT.hinglishWords, {keywordHighlight: true, keywordMode: "auto", keywordDensity: "medium"})].sort((a,b)=>a-b),
  kwFiller: [...cgSelectKeywords(INPUT.fillerWords, {keywordHighlight: true, keywordMode: "auto", keywordDensity: "low"})].sort((a,b)=>a-b),
  splitPyr: cgSplitLines(INPUT.sixWords, INPUT.sixWs, 24, 780, "2", "pyramid"),
  splitBal: cgSplitLines(INPUT.sixWords, INPUT.sixWs, 24, 780, "2", "balanced"),
  splitPause: cgSplitLines(INPUT.eightWords, INPUT.eightWs, 24, 780, "2", "pause"),
  split3: cgSplitLines(INPUT.eightWords, INPUT.eightWs, 24, 780, "3", "pyramid"),
  splitHinglish: cgSplitLines(INPUT.hinglishWords, [140, 130, 80], 24, 780, "2", "pyramid"),
  timings: cgWordTimings([0, 300, 600], 2000, defaultCinematicGlowConfig()).map(t => ({
    a0: t.a0, a1: t.a1, ga0: t.ga0, ga1: t.ga1, d0: t.d0, d1: t.d1, gd0: t.gd0, gd1: t.gd1, has_exit: t.hasExit
  })),
};
console.log(JSON.stringify(out));
"""
        payload = json.dumps({
            "words": sample_words,
            "hinglishWords": hinglish_words,
            "fillerWords": filler_only_words,
            "sixWords": six_words,
            "sixWs": six_ws,
            "eightWords": eight_words,
            "eightWs": eight_ws,
        })
        r_par = subprocess.run(
            [node_bin, "-e", f"const INPUT = {payload};\n" + harness],
            capture_output=True,
            text=True,
        )
        if r_par.returncode == 0:
            js_out = json.loads(r_par.stdout)
            check("Python <-> JS default config parity", js_out["defCfg"] == def_cfg,
                  f"diff keys: {[k for k in def_cfg if js_out['defCfg'].get(k) != def_cfg[k]]}")
            check("JS cgNormAnim & snake_case cleanCinematicGlowConfig parity",
                  js_out["normAlias"] == "cinematic_glow"
                  and js_out["snakeHydrated"]["glowColor"] == "22C55E"
                  and js_out["snakeHydrated"]["lineCount"] == "2"
                  and js_out["snakeHydrated"]["keywordHighlight"] is True,
                  str((js_out["normAlias"], js_out["snakeHydrated"]["glowColor"])))
            check("Python <-> JS keyword Auto parity", js_out["kwAuto"] == sorted(auto_md),
                  f"js={js_out['kwAuto']} py={sorted(auto_md)}")
            check("Python <-> JS keyword Custom multi-word parity", js_out["kwCustom"] == sorted(custom_only),
                  f"js={js_out['kwCustom']} py={sorted(custom_only)}")
            check("Python <-> JS Hinglish + guaranteed fallback keyword parity",
                  js_out["kwHinglish"] == sorted(hinglish_kw) and js_out["kwFiller"] == sorted(filler_kw),
                  f"js={js_out['kwHinglish']}/{js_out['kwFiller']} py={sorted(hinglish_kw)}/{sorted(filler_kw)}")
            check("Python <-> JS line split parity (pyramid, balanced, pause, 3-line, Hinglish 2-line)",
                  js_out["splitPyr"] == l2_pyr
                  and js_out["splitBal"] == l2_bal
                  and js_out["splitPause"] == l2_pause
                  and js_out["split3"] == l3_pyr
                  and js_out["splitHinglish"] == hinglish_lines,
                  f"js={js_out['splitPyr']}/{js_out['splitHinglish']} py={l2_pyr}/{hinglish_lines}")
            check("Python <-> JS word_timings parity", js_out["timings"] == ts_def,
                  f"js={js_out['timings']} py={ts_def}")
        else:
            check("Python <-> JS parity harness execution", False, r_par.stderr.strip())
    else:
        check("Extract JS Cinematic Glow helper block", False, "regex did not match")

# ---------------------------------------------------------------------------
# 8. Real FFmpeg libass subtitle burn-in with studio/fonts/Poppins-ExtraBold.ttf
# ---------------------------------------------------------------------------
def _ffp(x): return Path(x).resolve().as_posix().replace(":", r"\:")
ffmpeg_bin = shutil.which("ffmpeg")
if ffmpeg_bin:
    fonts_dir = Path("studio/fonts").resolve()
    for label, ass_path in [
        ("Cinematic Glow default ASS", ass_def),
        ("Cinematic Glow 180% boost ASS", ass_g180),
        ("Cinematic Glow keyword highlight ASS", ass_kw),
        ("Cinematic Glow drift+italic+outline ASS", ass_fancy),
    ]:
        out_mp4 = tmp / (ass_path.stem + ".mp4")
        vf = f"subtitles='{_ffp(ass_path)}':fontsdir='{_ffp(fonts_dir)}'"
        r_ff = subprocess.run([
            ffmpeg_bin, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=#121620:s=1080x1920:r=30:d=2.8",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(out_mp4),
        ], capture_output=True, text=True)
        check(f"FFmpeg libass renders {label} cleanly at 1080x1920",
              r_ff.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 10_000,
              r_ff.stderr.strip())

    # 8b. Pixel-level Z-order proof: 4:5 Split Bar white separator bar MUST stay UNDERNEATH captions
    cap_bar_test = {
        **cinematic_glow.default_cap(),
        "color": "22C55E",
        "size": 92,
        "x": 50.0,
        "y": 50.0,
        "cinematicGlow": {
            **cinematic_glow.default_config(),
            "glowColor": "22C55E",
            "glowIntensity": 120,
            "lineCount": "1",
            "shadowOpacity": 80,
        },
    }
    from studio import framed_split as fs_mod
    fs_geo = fs_mod.compute_framed_split_geometry({"separatorColor": "FFFFFF", "separatorThickness": 8, "splitRatio": 50}, 1080, 1920)
    sep = fs_geo["separator"]
    # Position the 1-line green caption dead-center on the separator bar
    cap_bar_test["y"] = round((sep["y"] + sep["h"] / 2.0) / 1920.0 * 100.0, 2)
    ass_bar = tmp / "bar_zorder.ass"
    txt_bar = render.build_ass([{"w": "OVERBAR", "s": 0.0, "e": 2.0}], 0.0, 2.0, "", cap_bar_test, [], 180, round(sep["y"] + sep["h"] / 2.0), show_hook=False)
    ass_bar.write_text(txt_bar, encoding="utf-8")
    fs_graph = render.framed_split_filter(fs_geo, 1280, 720)
    full_graph = fs_graph + f"[v0]ass='{_ffp(ass_bar)}':fontsdir='{_ffp(fonts_dir)}'[v1]"
    r_z = subprocess.run([
        ffmpeg_bin, "-y", "-v", "error",
        "-f", "lavfi", "-i", "color=c=#182030:s=1280x720:r=30:d=1.2",
        "-filter_complex", full_graph,
        "-map", "[v1]", "-ss", "0.6", "-frames:v", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ], capture_output=True)
    if r_z.returncode == 0 and len(r_z.stdout) == 1080 * 1920 * 3:
        buf = r_z.stdout
        y0, y1 = sep["y"], sep["y"] + sep["h"]
        green_on_bar = 0
        white_on_bar_edge = 0
        for y in range(y0, y1):
            row_off = y * 1080 * 3
            for x in range(340, 740):
                i = row_off + x * 3
                r, g, b = buf[i], buf[i + 1], buf[i + 2]
                if g > r + 40 and g > b + 40:
                    green_on_bar += 1
            for x in range(max(sep["x"], 20), min(sep["x"] + sep["w"], 80)):
                i = row_off + x * 3
                r, g, b = buf[i], buf[i + 1], buf[i + 2]
                if r > 240 and g > 240 and b > 240:
                    white_on_bar_edge += 1
        check("4:5 Split Bar white separator bar renders UNDERNEATH Cinematic Glow captions (pixel Z-order proof)",
              white_on_bar_edge > 300 and green_on_bar > 300,
              f"sep={sep} white_bar_edge_px={white_on_bar_edge} green_caption_over_bar_px={green_on_bar}")
    else:
        check("4:5 Split Bar white separator bar Z-order FFmpeg probe", False,
              r_z.stderr.decode("utf-8", "replace").strip())

    # 8c. End-to-end Hinglish "BOHOT ACCHI HAI" over 4:5 Split Bar:
    # Verify 2-line split + green keyword highlight + visible bloom halo + darkened ambient shadow over the white bar
    cap_hinglish = {
        **cinematic_glow.default_cap(),
        "size": 72,
        "x": 50.0,
        "y": round((sep["y"] + sep["h"] / 2.0) / 1920.0 * 100.0, 2),
        "cinematicGlow": {
            **cinematic_glow.default_config(),
            "keywordHighlight": True,
            "keywordMode": "auto",
            "keywordColor": "22C55E",
            "keywordMatchGlow": True,
            "lineCount": "2",
            "lineSplitStyle": "pyramid",
            "shadowOpacity": 75,
        },
    }
    ass_hing = tmp / "hinglish_split.ass"
    txt_hing = render.build_ass(
        hinglish_words, 0.0, 2.2, "", cap_hinglish, [], 180, round(sep["y"] + sep["h"] / 2.0), show_hook=False,
    )
    ass_hing.write_text(txt_hing, encoding="utf-8")
    dl_hing = parse_dialogue_lines(txt_hing)
    hing_ys = sorted({round(float(re.search(r"\\pos\((-?[\d.]+),(-?[\d.]+)\)", r["text"]).group(2)))
                      for r in dl_hing if r["layer"] == 3})
    check("Hinglish 'BOHOT ACCHI HAI' ASS emits 2 vertical rows + green keyword color &H5EC522&",
          len(hing_ys) == 2 and "&H5EC522&" in txt_hing,
          f"ys={hing_ys}")

    full_graph_h = fs_graph + f"[v0]ass='{_ffp(ass_hing)}':fontsdir='{_ffp(fonts_dir)}'[v1]"
    r_h = subprocess.run([
        ffmpeg_bin, "-y", "-v", "error",
        "-f", "lavfi", "-i", "color=c=#182030:s=1280x720:r=30:d=2.2",
        "-filter_complex", full_graph_h,
        "-map", "[v1]", "-ss", "1.1", "-frames:v", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ], capture_output=True)
    if r_h.returncode == 0 and len(r_h.stdout) == 1080 * 1920 * 3:
        buf = r_h.stdout
        green_px = 0
        soft_green_halo_px = 0
        darkened_bar_px = 0
        # Scan caption band around the 2 rows for green keyword core + softer green bloom halo
        for y in range(max(0, sep["y"] - 140), min(1920, sep["y"] + 150)):
            row_off = y * 1080 * 3
            for x in range(200, 880):
                i = row_off + x * 3
                r, g, b = buf[i], buf[i + 1], buf[i + 2]
                if g > r + 45 and g > b + 45:
                    green_px += 1
                elif g > r + 12 and g > b + 12 and g > 60:
                    soft_green_halo_px += 1
        # Check that Dark Ambient Shadow visibly darkens the white separator bar behind the text
        for y in range(sep["y"], sep["y"] + sep["h"]):
            row_off = y * 1080 * 3
            for x in range(360, 720):
                i = row_off + x * 3
                r, g, b = buf[i], buf[i + 1], buf[i + 2]
                if r < 230 and g < 230 and b < 230:
                    darkened_bar_px += 1
        check("FFmpeg real export renders visible green keyword core + bloom halo + dark ambient shadow over 4:5 Split Bar",
              green_px > 400 and soft_green_halo_px > 400 and darkened_bar_px > 200,
              f"green_core={green_px} soft_halo={soft_green_halo_px} darkened_bar={darkened_bar_px}")
    else:
        check("FFmpeg real export Hinglish pixel probe", False,
              r_h.stderr.decode("utf-8", "replace").strip())

    if HAS_FULL_ENV:
        src_vid = tmp / "src.mp4"
        subprocess.run([
            ffmpeg_bin, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(src_vid),
        ], check=True)
        render.install_fonts()
        out_dir = tmp / "clips"
        out_dir.mkdir(exist_ok=True)
        render.render_clip(
            src_vid, out_dir, "cg_split",
            {"start": 0.0, "end": 2.6, "hook": "CINEMATIC TEST", "look": cg_cleaned},
            clip_words, 1280, 720,
        )
        check("Full render_clip succeeds for combined 4:5 Split Bar + Cinematic Glow",
              (out_dir / "cg_split.mp4").is_file() and (out_dir / "cg_split.mp4").stat().st_size > 10_000)

shutil.rmtree(tmp, ignore_errors=True)
print(f"\n{len(fails)} failure(s): {fails}" if fails else "\nALL CINEMATIC GLOW TESTS PASSED")
sys.exit(1 if fails else 0)
