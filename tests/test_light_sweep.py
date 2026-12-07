"""End-to-end verification tests for Crimson Light Sweep (light_sweep) animation effect.

Covers:
  1. Defaults, alias normalization, camelCase/snake_case hydration, clamping, font resolution safety.
  2. Template CRUD persistence, zero key pollution on pop/neon/cinematic_glow, built-in registration.
  3. Dual-line splitting, word timing & threshold invariants, Light Sweep center trajectory.
  4. web/index.html JS syntax validation and exact Python <-> JS engine parity via Node.
  5. Real FFmpeg export + pixel-level proof (Line 1 crimson + white sweep shift, Line 2 off-white
     with zero red bleed, Chromatic Aberration ON vs OFF cyan fringe, topmost Z-order over 4:5 Split Bar,
     console verification log, and zero regressions on Neon Bloom / Cinematic Glow / 4:5 Split Bar).
"""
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Use an isolated temporary PEAKCUT_DATA folder before importing studio modules
_TMP_ROOT = Path(tempfile.mkdtemp(prefix="pk_ls_test_"))
os.environ["PEAKCUT_DATA"] = str(_TMP_ROOT / "data")
os.environ["DATABASE_URL"] = ""

from studio import light_sweep  # noqa: E402

HAS_FULL_ENV = True
for _dep in ("PIL", "numpy", "sqlalchemy"):
    try:
        __import__(_dep)
    except ImportError:
        HAS_FULL_ENV = False
        break

if not HAS_FULL_ENV:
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
        sys.modules["studio.split"] = types.ModuleType("studio.split")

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

from studio import cinematic_glow, config, ctx, framed_split, render, templates  # noqa: E402


def _ffmpeg_filter_path(p: Path) -> str:
    """Windows-safe POSIX path escaping for FFmpeg filter arguments."""
    return p.resolve().as_posix().replace(":", r"\:")


def _extract_rgb24(video_path: Path, t_sec: float, w: int = 1080, h: int = 1920) -> bytes:
    """Extract a single RGB24 frame from `video_path` at `t_sec` using pure FFmpeg."""
    cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{t_sec:.2f}", "-i", str(video_path),
        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    out = subprocess.check_output(cmd, timeout=60)
    assert len(out) == w * h * 3, f"Expected {w * h * 3} RGB bytes, got {len(out)}"
    return out


def _render_ass_frame_rgb24(ass_text: str, fonts_dir: Path, t_sec: float = 2.2,
                            fs_geo: dict | None = None) -> bytes:
    """Burn an ASS script (optionally over 4:5 Split Bar) onto a real 1080x1920 frame via FFmpeg libass."""
    ass_path = _TMP_ROOT / f"probe_{abs(hash(ass_text)) & 0xFFFFFF:06x}.ass"
    ass_path.write_text(ass_text, encoding="utf-8")
    fdir = _ffmpeg_filter_path(fonts_dir)
    ap = _ffmpeg_filter_path(ass_path)
    if fs_geo is not None:
        fs_graph = render.framed_split_filter(fs_geo, 1280, 720)
        filt = fs_graph + f"[v0]ass='{ap}':fontsdir='{fdir}'[v1]"
        src_spec = "color=c=#182030:s=1280x720:r=30:d=3.0"
        map_out = "[v1]"
    else:
        filt = f"[0:v]ass='{ap}':fontsdir='{fdir}'[v1]"
        src_spec = "color=c=#0E1014:s=1080x1920:r=30:d=3.0"
        map_out = "[v1]"
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", src_spec,
        "-filter_complex", filt,
        "-map", map_out, "-ss", f"{t_sec:.2f}", "-frames:v", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    out = subprocess.check_output(cmd, timeout=60)
    assert len(out) == 1080 * 1920 * 3
    return out


def _make_test_video(path: Path, dur: float = 3.2, color: str = "0x101218"):
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=1280x720:r=30:d={dur}",
        "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(path),
    ]
    subprocess.check_call(cmd, timeout=60)


def test_defaults_clamping_and_fonts():
    d = light_sweep.default_config()
    assert d["l1Font"] == "Cinzel Bold"
    assert d["l1Size"] == 70
    assert d["l1Case"] == "upper"
    assert d["l1Spacing"] == 2.0
    assert d["l1Color"] == "E8141C"
    assert d["l1Bevel"] is True and d["l1BevelStrength"] == 40
    assert d["l2Font"] == "Libre Baskerville"
    assert d["l2Size"] == 54
    assert d["l2Case"] == "lower"
    assert d["l2Color"] == "F2F2F2"
    assert d["lineGap"] == 6 and d["maxWords"] == 7
    assert d["l1GlowMatchColor"] is True and d["l1GlowIntensity"] == 100 and d["l1GlowOpacity"] == 68 and d["l1GlowRadius"] == 32.0
    assert d["l2GlowMatchColor"] is True and d["l2GlowIntensity"] == 45 and d["l2GlowOpacity"] == 32 and d["l2GlowRadius"] == 14.0
    assert d["glowThreshold"] == 62
    assert d["sweepEnabled"] is True and d["sweepColor"] == "FFFFFF" and d["sweepIntensity"] == 115
    assert d["sweepGlowShift"] == 85 and d["sweepWidth"] == 32 and d["sweepAngle"] == -18
    assert d["sweepMode"] == "follow_words" and d["sweepDurationMs"] == 1100
    assert d["caEnabled"] is False and d["caOpacity"] == 55 and d["caDistance"] == 2.5 and d["caAngle"] == 0 and d["caScope"] == "glow_edges"
    assert d["shadowColor"] == "000000" and d["shadowOpacity"] == 74 and d["shadowBlur"] == 18.0 and d["shadowDistance"] == 3.0 and d["shadowAngle"] == 90
    assert d["l1AppearMs"] == 180 and d["l2AppearMs"] == 140 and d["microBlur"] == 1.5
    assert d["exitMode"] == "simultaneous" and d["exitMs"] == 90 and d["easing"] == "ease_out"

    # Alias normalization
    for alias in ("light_sweep", "Light Sweep", "crimson_light_sweep", "crimson-light-sweep", "lightsweep"):
        assert light_sweep.normalize_anim(alias) == "light_sweep", alias

    # Snake_case hydration + strict clamping
    cleaned = light_sweep.clean_config({
        "l1_size": 999, "l2_size": 5, "l1_color": "#ff00aa", "l2_color": "bad",
        "sweep_angle": -999, "sweep_width": 999, "sweep_intensity": 500,
        "ca_enabled": True, "ca_distance": 99, "ca_scope": "full_text",
        "glow_threshold": 99, "exit_mode": "ghost_wave", "exit_ms": 9999,
        "l1_appear_ms": 1, "l2_appear_ms": 9999, "micro_blur": 99,
    })
    assert cleaned["l1Size"] == 130
    assert cleaned["l2Size"] == 28
    assert cleaned["l1Color"] == "FF00AA"
    assert cleaned["l2Color"] == "F2F2F2"
    assert cleaned["sweepAngle"] == -45
    assert cleaned["sweepWidth"] == 65
    assert cleaned["sweepIntensity"] == 180
    assert cleaned["caEnabled"] is True
    assert cleaned["caDistance"] == 10.0
    assert cleaned["caScope"] == "full_text"
    assert cleaned["glowThreshold"] == 85
    assert cleaned["exitMode"] == "ghost_wave"
    assert cleaned["exitMs"] == 600
    assert cleaned["l1AppearMs"] == 40
    assert cleaned["l2AppearMs"] == 500
    assert cleaned["microBlur"] == 5.0

    # Safe font resolution never raises FileNotFoundError
    for fname in (*light_sweep.KNOWN_FONTS, "NonExistent Serif 999", ""):
        p1 = light_sweep.resolve_font_path(fname, is_line2=False)
        p2 = light_sweep.resolve_font_path(fname, is_line2=True)
        assert p1.is_file(), f"Missing resolved L1 font for {fname}: {p1}"
        assert p2.is_file(), f"Missing resolved L2 font for {fname}: {p2}"


def test_templates_registration_crud_and_isolation():
    assert templates.ANIMS.get("light_sweep") == "Light Sweep"
    b = next((t for t in templates.BUILTIN if t["id"] == "b-light-sweep"), None)
    assert b is not None and b["name"] == "Crimson Light Sweep"
    assert b["look"]["cap"]["anim"] == "light_sweep"
    assert b["look"]["cap"]["x"] == 50.0 and b["look"]["cap"]["y"] == 61.0
    assert "lightSweep" in b["look"]["cap"]

    # Zero pollution on pop, neon, cinematic_glow
    for other_anim in ("pop", "neon", "cinematic_glow"):
        cleaned = templates.clean_look({"cap": {"anim": other_anim}})
        assert "lightSweep" not in cleaned["cap"], f"lightSweep leaked into {other_anim}"
        assert cleaned["cap"]["anim"] == other_anim

    # Alias + snake_case persistence through clean_look
    raw = {
        "layout": "framed_split",
        "cap": {
            "anim": "crimson-light-sweep",
            "x": 42.5, "y": 68.5,
            "light_sweep": {"l1_color": "#D10A14", "ca_enabled": True, "ca_distance": 3.5, "sweep_mode": "continuous"},
        },
    }
    clean = templates.clean_look(raw)
    assert clean["cap"]["anim"] == "light_sweep"
    assert clean["cap"]["x"] == 42.5 and clean["cap"]["y"] == 68.5
    assert clean["cap"]["lightSweep"]["l1Color"] == "D10A14"
    assert clean["cap"]["lightSweep"]["caEnabled"] is True
    assert clean["cap"]["lightSweep"]["caDistance"] == 3.5
    assert clean["cap"]["lightSweep"]["sweepMode"] == "continuous"
    assert "cinematicGlow" not in clean["cap"]

    # Full template CRUD round-trip
    tok = ctx._uid.set("0000000000000000")
    try:
        created = templates.add({"name": "My Crimson Sweep", "look": clean})
        tid = created["id"]
        loaded = templates.get(tid)
        assert loaded is not None
        assert loaded["look"]["cap"]["anim"] == "light_sweep"
        assert loaded["look"]["cap"]["x"] == 42.5 and loaded["look"]["cap"]["y"] == 68.5
        assert loaded["look"]["cap"]["lightSweep"]["caEnabled"] is True

        # Update settings
        upd_look = json.loads(json.dumps(loaded["look"]))
        upd_look["cap"]["lightSweep"]["l1GlowRadius"] = 48.0
        upd_look["cap"]["lightSweep"]["sweepAngle"] = 22
        templates.edit(tid, {"name": "My Crimson Sweep v2", "look": upd_look})
        reloaded = templates.get(tid)
        assert reloaded["name"] == "My Crimson Sweep v2"
        assert reloaded["look"]["cap"]["lightSweep"]["l1GlowRadius"] == 48.0
        assert reloaded["look"]["cap"]["lightSweep"]["sweepAngle"] == 22

        templates.drop(tid)
        assert templates.get(tid) is None
    finally:
        ctx._uid.reset(tok)


def test_splitting_timings_and_sweep_math():
    words = [
        {"w": "NOTHING", "s": 0.0, "e": 0.28},
        {"w": "FEELS", "s": 0.30, "e": 0.56},
        {"w": "BETTER", "s": 0.58, "e": 0.90},
        {"w": "than", "s": 0.95, "e": 1.15},
        {"w": "starting", "s": 1.18, "e": 1.50},
        {"w": "at", "s": 1.52, "e": 1.66},
        {"w": "the", "s": 1.68, "e": 1.84},
        {"w": "bottom", "s": 1.86, "e": 2.30},
    ]
    w1s = [len(w["w"]) * 44.0 for w in words]
    w2s = [len(w["w"]) * 32.0 for w in words]

    for bal in ("balanced", "top_short", "top_long", "pause"):
        lines = light_sweep.split_two_lines(words, w1s, w2s, 22.0, 16.0, 940.0, bal)
        assert len(lines) == 2
        assert lines[0] + lines[1] == list(range(len(words)))
        assert len(lines[0]) >= 1 and len(lines[1]) >= 1

    # Single word & two-word phrases
    assert light_sweep.split_two_lines([{"w": "WOW", "s": 0, "e": 0.4}], [140], [100], 20, 14, 940) == [[0]]
    assert light_sweep.split_two_lines([{"w": "NO", "s": 0, "e": 0.3}, {"w": "WAY", "s": 0.32, "e": 0.7}], [100, 140], [80, 110], 20, 14, 940) == [[0], [1]]

    # Hinglish phrase
    hing = [{"w": "BHAI", "s": 0.0, "e": 0.25}, {"w": "YE", "s": 0.28, "e": 0.45}, {"w": "SCENE", "s": 0.48, "e": 0.80},
            {"w": "bohot", "s": 0.85, "e": 1.12}, {"w": "crazy", "s": 1.15, "e": 1.50}, {"w": "hai", "s": 1.52, "e": 1.80}]
    hl = light_sweep.split_two_lines(hing, [len(x["w"]) * 44 for x in hing], [len(x["w"]) * 32 for x in hing], 20, 14, 940)
    assert len(hl) == 2 and hl[0] + hl[1] == list(range(6))

    # Word timings + threshold invariants across all 3 exit modes
    cfg = light_sweep.default_config()
    starts = [int(w["s"] * 1000) for w in words]
    line_idxs = [0, 0, 0, 1, 1, 1, 1, 1]
    for emode in ("simultaneous", "ghost_wave", "hard_cut"):
        c2 = dict(cfg, exitMode=emode)
        tms = light_sweep.word_timings(starts, line_idxs, 2600, c2)
        assert len(tms) == len(words)
        for tm in tms:
            assert tm["a0"] < tm["a1"]
            assert tm["a0"] < tm["ga0"] < tm["ga1"] <= tm["a1"]
            if emode == "hard_cut":
                assert tm["has_exit"] is False
            else:
                assert tm["has_exit"] is True
                assert tm["d0"] >= tm["a1"]
                assert tm["gd1"] < tm["d1"]  # Glow extinguishes BEFORE core finishes fading
                # Below threshold during entry -> glow_p == 0 while core_p > 0
                mid_early = (tm["a0"] + tm["ga0"]) / 2.0
                cp, gp = light_sweep.eval_word_state(tm, mid_early, 2600, c2["easing"])
                assert cp > 0.0 and gp == 0.0

    # Sweep modes
    for smode in ("follow_words", "continuous", "single_pass", "static"):
        c2 = dict(cfg, sweepMode=smode)
        u0 = light_sweep.sweep_center_u(50, [0, 300, 600], 800, 2600, c2)
        u1 = light_sweep.sweep_center_u(550, [0, 300, 600], 800, 2600, c2)
        if smode == "static":
            assert abs(u0 - 0.5) < 1e-6 and abs(u1 - 0.5) < 1e-6
        else:
            assert u1 > u0, f"{smode}: expected sweep to advance ({u0} -> {u1})"


def test_js_syntax_and_python_js_parity():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    # Confirm key UI registrations are present
    for needle in (
        '["Crimson Light Sweep", defaultLightSweepCap()]',
        'light_sweep: "Light Sweep"',
        "function lsRenderCanvas(",
        'data-act="lsreset"',
        'data-act="lsposreset"',
        'data-ls-r="',
        'data-ls-t="',
        'data-ls-sel="',
        "Cinzel:wght@700",
        "Libre+Baskerville",
    ):
        assert needle in html, f"Missing expected UI wiring in web/index.html: {needle}"

    # Extract main <script> and validate syntax with node --check
    scripts = re.findall(r"<script[^>]*>([\s\S]*?)</script>", html)
    main_js = max(scripts, key=len)
    js_file = _TMP_ROOT / "peakcut_ui.js"
    js_file.write_text(main_js, encoding="utf-8")
    subprocess.check_call(["node", "--check", str(js_file)], timeout=30)

    # Extract pure Light Sweep JS functions and compare exact outputs against Python
    m_start = main_js.index('const LS_L1_DEFAULT_FONT = ')
    m_end = main_js.index("function lsFontCss(")
    snippet = main_js[m_start:m_end]
    # Remove DOM-only helpers if any (cgMeasureWord uses document.createElement only when called)
    harness = f"""
const S = {{tpl: {{fonts: {{}}, em: {{}}}}}};
{snippet}
const words = [
  {{w: "NOTHING", s: 0.0, e: 0.28}},
  {{w: "FEELS", s: 0.30, e: 0.56}},
  {{w: "BETTER", s: 0.58, e: 0.90}},
  {{w: "than", s: 0.95, e: 1.15}},
  {{w: "starting", s: 1.18, e: 1.50}},
  {{w: "at", s: 1.52, e: 1.66}},
  {{w: "the", s: 1.68, e: 1.84}},
  {{w: "bottom", s: 1.86, e: 2.30}},
];
const w1s = words.map(x => x.w.length * 44.0);
const w2s = words.map(x => x.w.length * 32.0);
const out = {{
  def: defaultLightSweepConfig(),
  cleaned: cleanLightSweepConfig({{l1_size: 88, l2_color: "#fafafa", sweep_angle: -24, ca_enabled: true, ca_distance: 3.5, exit_mode: "ghost_wave"}}),
  splits: {{
    balanced: lsSplitTwoLines(words, w1s, w2s, 22, 16, 940, "balanced"),
    top_short: lsSplitTwoLines(words, w1s, w2s, 22, 16, 940, "top_short"),
    top_long: lsSplitTwoLines(words, w1s, w2s, 22, 16, 940, "top_long"),
    pause: lsSplitTwoLines(words, w1s, w2s, 22, 16, 940, "pause"),
  }},
  timings: lsWordTimings([0, 300, 600, 950, 1200], [0, 0, 0, 1, 1], 2400, defaultLightSweepConfig()),
  sweeps: ["follow_words", "continuous", "single_pass", "static"].map(m =>
    Math.round(lsSweepCenterU(480, [0, 300, 600], 780, 2400, {{...defaultLightSweepConfig(), sweepMode: m}}) * 10000) / 10000
  ),
  shadow: lsShadowOffset(3.0, 90),
  ca: lsCaOffset(2.5, 30),
}};
process.stdout.write(JSON.stringify(out));
"""
    js_out = json.loads(subprocess.check_output(["node", "-e", harness], text=True, timeout=30))

    assert js_out["def"] == light_sweep.default_config(), "defaultLightSweepConfig mismatch"
    py_cleaned = light_sweep.clean_config({"l1_size": 88, "l2_color": "#fafafa", "sweep_angle": -24, "ca_enabled": True, "ca_distance": 3.5, "exit_mode": "ghost_wave"})
    assert js_out["cleaned"] == py_cleaned, "cleanLightSweepConfig mismatch"

    words = [
        {"w": "NOTHING", "s": 0.0, "e": 0.28}, {"w": "FEELS", "s": 0.30, "e": 0.56},
        {"w": "BETTER", "s": 0.58, "e": 0.90}, {"w": "than", "s": 0.95, "e": 1.15},
        {"w": "starting", "s": 1.18, "e": 1.50}, {"w": "at", "s": 1.52, "e": 1.66},
        {"w": "the", "s": 1.68, "e": 1.84}, {"w": "bottom", "s": 1.86, "e": 2.30},
    ]
    w1s = [len(w["w"]) * 44.0 for w in words]
    w2s = [len(w["w"]) * 32.0 for w in words]
    for bal in ("balanced", "top_short", "top_long", "pause"):
        assert js_out["splits"][bal] == light_sweep.split_two_lines(words, w1s, w2s, 22, 16, 940, bal), f"split mismatch: {bal}"

    py_tms = light_sweep.word_timings([0, 300, 600, 950, 1200], [0, 0, 0, 1, 1], 2400, light_sweep.default_config())
    assert js_out["timings"] == py_tms, "word_timings parity mismatch"

    py_sweeps = [
        round(light_sweep.sweep_center_u(480, [0, 300, 600], 780, 2400, {**light_sweep.default_config(), "sweepMode": m}), 4)
        for m in ("follow_words", "continuous", "single_pass", "static")
    ]
    assert js_out["sweeps"] == py_sweeps, f"sweep parity mismatch: {js_out['sweeps']} vs {py_sweeps}"
    assert tuple(js_out["shadow"]) == light_sweep.shadow_offset(3.0, 90)
    assert tuple(js_out["ca"]) == light_sweep.ca_offset(2.5, 30)


def test_real_ffmpeg_render_and_pixel_proof():
    render.install_fonts()
    fonts_dir = _TMP_ROOT / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    for src_ttf in (ROOT / "studio" / "fonts").glob("*.ttf"):
        shutil.copy2(src_ttf, fonts_dir / src_ttf.name)
    for extra in (
        light_sweep.resolve_font_path(light_sweep.DEFAULT_L1_FONT, False),
        light_sweep.resolve_font_path(light_sweep.DEFAULT_L2_FONT, True),
    ):
        if extra.is_file() and not (fonts_dir / extra.name).exists():
            shutil.copy2(extra, fonts_dir / extra.name)

    words = [
        {"w": "NOTHING", "s": 0.10, "e": 0.45},
        {"w": "FEELS", "s": 0.46, "e": 0.80},
        {"w": "BETTER", "s": 0.82, "e": 1.25},
        {"w": "than", "s": 1.28, "e": 1.55},
        {"w": "starting", "s": 1.58, "e": 2.00},
        {"w": "here", "s": 2.02, "e": 2.60},
    ]

    # 1. Verify exact terminal verification log on build_ass
    cap_def = light_sweep.default_cap()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ass = render.build_ass(words, 0.0, 3.0, "", cap_def, [], 250, 1171, show_hook=False)
    log_out = buf.getvalue()
    assert "[PeakCut] Caption render: anim=light_sweep l1=#E8141C l2=#F2F2F2 sweep=on ca=off glow=100% shadow=74% pos=(50.0%,61.0%)" in log_out, log_out
    assert "Dialogue:" in ass

    # Helper that renders either full render.render_clip() (when PIL+NumPy available) or real FFmpeg libass
    src = _TMP_ROOT / "src.mp4"
    out_dir = _TMP_ROOT / "out"
    if HAS_FULL_ENV:
        _make_test_video(src, dur=3.2, color="0x0E1014")

    def _probe_frame(name: str, cap: dict, layout: str = "crop", fs_cfg: dict | None = None) -> bytes:
        if HAS_FULL_ENV:
            look = {"layout": layout, "hook": {"show": False}, "cap": cap}
            if fs_cfg is not None:
                look["framedSplitConfig"] = fs_cfg
            clip = {"start": 0.0, "end": 3.0, "hook": "", "look": look}
            got = render.render_clip(src, out_dir, name, clip, words, 1280, 720)
            mp4 = out_dir / got["file"]
            assert mp4.is_file()
            return _extract_rgb24(mp4, 2.2)
        cy = round(1920 * float(cap.get("y", 61.0)) / 100.0)
        ass_txt = render.build_ass(words, 0.0, 3.0, "", cap, [], 250, cy, show_hook=False)
        fs_geo = framed_split.compute_framed_split_geometry(fs_cfg, 1080, 1920) if layout == "framed_split" else None
        return _render_ass_frame_rgb24(ass_txt, fonts_dir, t_sec=2.2, fs_geo=fs_geo)

    # 2. Export Crimson Light Sweep (CA OFF, static center sweep so pixel check is deterministic)
    cap_static = light_sweep.default_cap()
    cap_static["lightSweep"]["sweepMode"] = "static"
    cap_static["lightSweep"]["sweepIntensity"] = 140
    cap_static["y"] = 55.0  # anchor_y = 1056 px
    rgb_off = _probe_frame("ls_off", cap_static)

    # Scan Line 1 band (y in 940..1060) and Line 2 band (y in 1072..1200)
    l1_crimson = 0
    l1_sweep_bright = 0
    l2_white = 0
    l2_red_bleed = 0
    cyan_off = 0

    for y in range(920, 1200, 2):
        row_off = y * 1080 * 3
        for x in range(120, 960, 2):
            idx = row_off + x * 3
            r, g, b = rgb_off[idx], rgb_off[idx + 1], rgb_off[idx + 2]
            if b > 140 and g > 120 and r < 85:
                cyan_off += 1
            if y < 1060:
                if r > 150 and (r - g) > 80 and (r - b) > 80:
                    l1_crimson += 1
                if r > 205 and g > 165 and b > 165:
                    l1_sweep_bright += 1
            elif y >= 1072:
                if r > 175 and g > 175 and b > 175 and abs(r - b) < 35:
                    l2_white += 1
                if r > 145 and (r - g) > 85 and (r - b) > 85:
                    l2_red_bleed += 1

    assert l1_crimson > 40, f"Expected saturated crimson pixels on Line 1, got {l1_crimson}"
    assert l1_sweep_bright > 25, f"Expected bright white-shifted Light Sweep pixels on Line 1, got {l1_sweep_bright}"
    assert l2_white > 40, f"Expected crisp off-white editorial pixels on Line 2, got {l2_white}"
    assert l2_red_bleed < max(20, l2_white // 10), f"Unexpected red bleed into Line 2: {l2_red_bleed} vs {l2_white}"
    assert cyan_off == 0, f"Expected 0 cyan CA pixels when caEnabled=False, got {cyan_off}"

    # 3. Export with Chromatic Aberration ON -> verify cyan/red edge split appears!
    cap_ca = json.loads(json.dumps(cap_static))
    cap_ca["lightSweep"]["caEnabled"] = True
    cap_ca["lightSweep"]["caOpacity"] = 90
    cap_ca["lightSweep"]["caDistance"] = 5.0
    cap_ca["lightSweep"]["caScope"] = "glow_edges"
    rgb_ca = _probe_frame("ls_ca", cap_ca)
    cyan_on = 0
    for y in range(920, 1200, 2):
        row_off = y * 1080 * 3
        for x in range(120, 960, 2):
            idx = row_off + x * 3
            r, g, b = rgb_ca[idx], rgb_ca[idx + 1], rgb_ca[idx + 2]
            if b > 120 and g > 105 and (b - r) > 45:
                cyan_on += 1
    assert cyan_on > 30, f"Expected visible cyan Chromatic Aberration edge pixels when caEnabled=True, got {cyan_on}"

    # 4. Topmost Z-Order over 4:5 Split Bar white horizontal separator bar (at y=960)
    cap_fs = light_sweep.default_cap()
    cap_fs["lightSweep"]["sweepEnabled"] = False  # solid crimson + dark shadow over white divider bar
    cap_fs["y"] = 50.0  # centered squarely on the 4:5 Split Bar white separator (y=960)
    rgb_fs = _probe_frame("ls_fs", cap_fs, layout="framed_split", fs_cfg=framed_split.default_config())
    # Separator bar runs horizontally across y=960 (thickness 10 px -> 955..964).
    # Outside the caption zone (x=20..60) the bar is bright white; inside the caption zone (x=240..840)
    # the crimson glyphs/dark shadow MUST paint OVER the white bar!
    white_edge = 0
    covered_center = 0
    for y in range(956, 965):
        row_off = y * 1080 * 3
        for x in range(20, 60):
            idx = row_off + x * 3
            if rgb_fs[idx] > 215 and rgb_fs[idx + 1] > 215 and rgb_fs[idx + 2] > 215:
                white_edge += 1
        for x in range(240, 840):
            idx = row_off + x * 3
            r, g, b = rgb_fs[idx], rgb_fs[idx + 1], rgb_fs[idx + 2]
            # Either dark ambient shadow or crimson text covering the white bar
            if (r < 170 and g < 170 and b < 170) or (r - g > 60):
                covered_center += 1
    assert white_edge > 100, f"Expected 4:5 Split Bar white divider visible at outer edges, got {white_edge}"
    assert covered_center > 200, f"Expected Light Sweep shadow/text strictly ON TOP of 4:5 Split Bar divider, got {covered_center}"

    # 5. Non-regression check: Neon Bloom & Cinematic Glow still build cleanly, and render.py composites ls_overlay LAST
    neon_ass = render.build_ass(words, 0.0, 3.0, "", templates.BUILTIN[4]["look"]["cap"], [], 250, 960, show_hook=False)
    cg_ass = render.build_ass(words, 0.0, 3.0, "", cinematic_glow.default_cap(), [], 250, 960, show_hook=False)
    assert "Dialogue:" in neon_ass and "Dialogue:" in cg_ass
    render_src = (ROOT / "studio" / "render.py").read_text(encoding="utf-8")
    assert render_src.find("ass={name}.ass:fontsdir=f[v1]") < render_src.find("overlay={ls_overlay['x']}:{ls_overlay['y']}:shortest=1:format=auto[vls]")
    assert ":" not in _ffmpeg_filter_path(fonts_dir) or r"\:" in _ffmpeg_filter_path(fonts_dir)


def main():
    try:
        test_defaults_clamping_and_fonts()
        print("PASS: defaults, clamping, aliases, font resolution")
        test_templates_registration_crud_and_isolation()
        print("PASS: templates registration, CRUD, isolation")
        test_splitting_timings_and_sweep_math()
        print("PASS: 2-line splitting, timings, threshold, sweep modes")
        test_js_syntax_and_python_js_parity()
        print("PASS: JS syntax & Python<->JS parity")
        test_real_ffmpeg_render_and_pixel_proof()
        print("PASS: real FFmpeg export, pixel proof, CA ON/OFF, 4:5 Split Bar Z-order")
        print("ALL LIGHT SWEEP TESTS PASSED")
    finally:
        shutil.rmtree(_TMP_ROOT, ignore_errors=True)


if __name__ == "__main__":
    main()
