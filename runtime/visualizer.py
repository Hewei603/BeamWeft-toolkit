"""Publication-grade optical visualization module for BeamWeft Agent Toolkit.

Zero external plotting dependencies beyond numpy + Pillow (already bundled).
Generates clean, self-contained vector SVGs and lossless 2D false-color PNGs:
  - Optical bench layout schematics (mirrors, lenses, thick lenses, crystals, GRIN, apertures,
    observation planes, spectral-colored beam envelopes & waist callouts)
  - Quantitative axial beam-radius profiles (T/S + incident paths)
  - 1D stability & spot-radius scans and 2D stability maps
  - 1D study charts (SHG/SFG/Raman, coatings, heat, caustics, waveforms)
  - 2D transverse intensity heatmaps (embedded PNG + vector axes/colorbar/2-sigma ellipse + raw PNG)
  - Multi-section SystemChain overview and multi-wavelength axial beam profiles
  - v2: piecewise-compressed legible layouts, collision-free labels, dimension lines,
    auto-zoomed w(z) with z/w callouts + diameter axis, CJK fonts, and an optional
    matplotlib report-ready overview.png (layout + enlarged w(z)).
"""
from __future__ import annotations

import base64
from html import escape
import io
import math

import numpy as np
from PIL import Image, ImageDraw


# Exact spectral stops from workbench/frontend/src/components/BeamLight.js
SPECTRAL_STOPS = (
    (380.0, (180, 149, 250)),
    (440.0, (161, 151, 255)),
    (470.0, (115, 159, 246)),
    (485.0, (103, 207, 239)),
    (500.0, (89, 228, 206)),
    (530.0, (112, 228, 150)),
    (555.0, (165, 228, 118)),
    (580.0, (244, 222, 120)),
    (605.0, (248, 171, 112)),
    (640.0, (247, 133, 127)),
    (780.0, (242, 113, 121)),
)

# Dark-mode vs light-mode adjusted hues so light paper backgrounds remain vivid and legible
SPECTRAL_STOPS_LIGHT = (
    (380.0, (116, 72, 212)),
    (440.0, (86, 78, 218)),
    (470.0, (36, 102, 210)),
    (485.0, (18, 136, 184)),
    (500.0, (13, 152, 136)),
    (530.0, (22, 154, 78)),
    (555.0, (94, 154, 24)),
    (580.0, (196, 146, 12)),
    (605.0, (214, 102, 24)),
    (640.0, (214, 58, 52)),
    (780.0, (196, 38, 54)),
)

# Near-IR pseudo-colours (invisible light): 808 pump -> rose, 1064 -> gold-amber, 1180 Raman -> coral-magenta, 1550 -> violet, mid-IR -> stone
IR_STOPS_LIGHT = ((780, (196, 38, 54)), (808, (190, 24, 120)), (940, (200, 70, 40)),
                  (976, (209, 102, 32)), (1030, (151, 145, 24)), (1064, (217, 119, 6)),
                  (1177, (219, 39, 119)), (1550, (147, 51, 234)), (2000, (87, 83, 78)))
IR_STOPS_DARK = ((780, (242, 113, 121)), (808, (244, 114, 182)), (940, (251, 146, 60)),
                 (976, (248, 164, 67)), (1030, (203, 214, 76)), (1064, (251, 191, 36)),
                 (1177, (251, 113, 133)), (1550, (217, 70, 239)), (2000, (214, 211, 209)))
UV_STOPS_LIGHT = ((266, (67, 62, 187)), (355, (123, 39, 168)))
UV_STOPS_DARK = ((266, (114, 111, 249)), (355, (165, 93, 225)))

PALETTE_LIGHT = ("#007359", "#7c4aa6", "#c25e00", "#1e66b0", "#b8336a", "#4d7c0f")
PALETTE_DARK = ("#4dd4bd", "#c099e8", "#f3b16e", "#6bb3f8", "#f48fb1", "#a3e635")

# Compact Inferno-like perceptually uniform LUT control points (0..1 -> RGB)
INFERNO_STOPS = (
    (0.00, (4, 4, 14)),
    (0.18, (48, 18, 92)),
    (0.38, (124, 32, 112)),
    (0.58, (194, 62, 74)),
    (0.76, (238, 124, 34)),
    (0.90, (252, 198, 62)),
    (1.00, (252, 252, 196)),
)


def theme_tokens(theme: str = "light") -> dict[str, str]:
    if str(theme).strip().lower() == "dark":
        return {
            "bg": "#0f1419",
            "panel": "#161e26",
            "border": "#2a3846",
            "grid": "#22303c",
            "axis": "#6f8699",
            "text": "#e6edf3",
            "muted": "#93a5b6",
            "cavity": "#cbd5e1",
            "mirror": "#7dd3fc",
            "mirror_back": "#475569",
            "lens": "#5eead4",
            "crystal_fill": "#1e3a52",
            "crystal_stroke": "#60a5fa",
            "grin_fill": "#2d2649",
            "grin_stroke": "#a78bfa",
            "aperture": "#f59e0b",
            "plane": "#38bdf8",
            "stable_fill": "#134e4a",
            "stable_stroke": "#2dd4bf",
            "single_fill": "#453013",
            "unstable_fill": "#1f2933",
            "invalid_fill": "#4c1d24",
            "waist": "#fbbf24",
            "badge_bg": "#1e2936",
        }
    return {
        "bg": "#fafbf8",
        "panel": "#ffffff",
        "border": "#d6ddd8",
        "grid": "#e5ebe7",
        "axis": "#5e7068",
        "text": "#1f2f2a",
        "muted": "#5c6f67",
        "cavity": "#64748b",
        "mirror": "#0f628a",
        "mirror_back": "#94a3b8",
        "lens": "#0d826c",
        "crystal_fill": "#dbeafe",
        "crystal_stroke": "#2563eb",
        "grin_fill": "#ede9fe",
        "grin_stroke": "#7c3aed",
        "aperture": "#b45309",
        "plane": "#0284c7",
        "stable_fill": "#d1fae5",
        "stable_stroke": "#059669",
        "single_fill": "#fef3c7",
        "unstable_fill": "#eef2f0",
        "invalid_fill": "#fee2e2",
        "waist": "#d97706",
        "badge_bg": "#eef3f0",
    }


def wavelength_color(wavelength_nm: float | None, *, theme: str = "light") -> str:
    if wavelength_nm is None or not isinstance(wavelength_nm, (int, float)) or not math.isfinite(wavelength_nm) or wavelength_nm <= 0:
        return "#94a3b8" if theme == "dark" else "#64748b"
    if float(wavelength_nm) > 780.0:
        stops = IR_STOPS_DARK if theme == "dark" else IR_STOPS_LIGHT
        nm = min(float(wavelength_nm), stops[-1][0])
    else:
        stops = (UV_STOPS_DARK + SPECTRAL_STOPS if theme == "dark" else UV_STOPS_LIGHT + SPECTRAL_STOPS_LIGHT)
        nm = max(stops[0][0], float(wavelength_nm))
    hi = next((i for i, (wl, _) in enumerate(stops) if wl >= nm), len(stops) - 1)
    lo = max(0, hi - 1)
    wl_l, rgb_l = stops[lo]
    wl_r, rgb_r = stops[hi]
    frac = 0.0 if hi == lo else (nm - wl_l) / (wl_r - wl_l)
    rgb = [round(rgb_l[i] + frac * (rgb_r[i] - rgb_l[i])) for i in range(3)]
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _fmt(v: float | None, digits: int = 4) -> str:
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(v):
        return "—"
    return f"{v:.{digits}g}"


def _nested(data, path):
    parts = str(path).split(".")
    def read(value, i):
        if i == len(parts):
            return value
        key = parts[i]
        if isinstance(value, list):
            if key == "*":
                return [read(row, i + 1) for row in value]
            if key.isdecimal() and int(key) < len(value):
                return read(value[int(key)], i + 1)
        if isinstance(value, dict):
            return read(value.get(key), i + 1)
        return None
    return read(data, 0)


# =============================================================================
# 1. Entity Optical Bench Layout Schematic (layout.svg)
# =============================================================================
def _element_positions(elements: list[dict]) -> list[tuple[dict, float, float]]:
    out = []
    z = 0.0
    for el in elements:
        length = float(el.get("length_mm") or 0.0)
        out.append((el, z, z + length))
        z += length
    return out


def _draw_element_glyph(svg: list[str], el: dict, x0: float, x1: float, cy: float, half_h: float, tk: dict, label_y_offset: float):
    kind = el.get("kind", "")
    name = str(el.get("name") or kind)
    cx = 0.5 * (x0 + x1)
    h = half_h * 0.86

    if kind == "space":
        n = el.get("n")
        length = float(el.get("length_mm") or 0.0)
        is_medium = (n is not None and float(n) > 1.0005) or bool(el.get("medium_role"))
        if is_medium and length > 0:
            w = max(x1 - x0, 6.0)
            rx0 = cx - w / 2.0
            svg.append(
                f'<rect x="{rx0:.2f}" y="{cy - h * 0.72:.2f}" width="{w:.2f}" height="{h * 1.44:.2f}" '
                f'rx="3" fill="{tk["crystal_fill"]}" fill-opacity="0.55" stroke="{tk["crystal_stroke"]}" stroke-width="1.6"/>'
            )
            sub = f"n={float(n):.3g} · {length:g}mm" if n else f"{length:g}mm"
            svg.append(f'<text x="{cx:.2f}" y="{cy - h * 0.72 - 18 + label_y_offset:.2f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="{tk["text"]}">{escape(name[:18])}</text>')
            svg.append(f'<text x="{cx:.2f}" y="{cy - h * 0.72 - 6 + label_y_offset:.2f}" text-anchor="middle" font-size="9.5" fill="{tk["muted"]}">{escape(sub)}</text>')
        if el.get("clear_aperture"):
            _draw_aperture(svg, x0, cy, half_h, tk, name if not is_medium else None)
        return

    if kind == "mirror":
        R = el.get("radius_mm")
        aoi = float(el.get("aoi_deg") or 0.0)
        # Concave R>0 bows outward slightly; convex R<0 bows inward; flat is straight bar
        sag = 0.0 if R is None else (11.0 if float(R) > 0 else -11.0)
        # Draw reflective arc facing the cavity (or flat)
        if abs(sag) < 0.1:
            svg.append(f'<line x1="{x0:.2f}" y1="{cy - h:.2f}" x2="{x0:.2f}" y2="{cy + h:.2f}" stroke="{tk["mirror"]}" stroke-width="3.2" stroke-linecap="round"/>')
            # Backing hatch
            for k in range(-4, 5):
                yk = cy + k * (h / 5.0)
                svg.append(f'<line x1="{x0 + 2:.2f}" y1="{yk:.2f}" x2="{x0 + 7:.2f}" y2="{yk - 4:.2f}" stroke="{tk["mirror_back"]}" stroke-width="1"/>')
        else:
            svg.append(
                f'<path d="M {x0 - sag * 0.35:.2f} {cy - h:.2f} Q {x0 + sag:.2f} {cy:.2f} {x0 - sag * 0.35:.2f} {cy + h:.2f}" '
                f'fill="none" stroke="{tk["mirror"]}" stroke-width="3.2" stroke-linecap="round"/>'
            )
            svg.append(
                f'<path d="M {x0 - sag * 0.35 + 3.5:.2f} {cy - h:.2f} Q {x0 + sag + 3.5:.2f} {cy:.2f} {x0 - sag * 0.35 + 3.5:.2f} {cy + h:.2f}" '
                f'fill="none" stroke="{tk["mirror_back"]}" stroke-width="1.2" stroke-dasharray="3 3"/>'
            )
        spec = "Flat" if R is None else f"R={float(R):g}"
        if aoi:
            spec += f" @{aoi:g}°"
        svg.append(f'<text x="{x0:.2f}" y="{cy - h - 18 + label_y_offset:.2f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="{tk["text"]}">{escape(name[:16])}</text>')
        svg.append(f'<text x="{x0:.2f}" y="{cy - h - 6 + label_y_offset:.2f}" text-anchor="middle" font-size="9.5" fill="{tk["muted"]}">{escape(spec)}</text>')
        if el.get("clear_aperture"):
            _draw_aperture(svg, x0, cy, half_h, tk, None)
        return

    if kind == "lens":
        f = el.get("focal_mm")
        pos = f is None or float(f) >= 0
        bulge = 8.0 if pos else -6.0
        if pos:
            svg.append(
                f'<path d="M {x0:.2f} {cy - h:.2f} Q {x0 + bulge:.2f} {cy:.2f} {x0:.2f} {cy + h:.2f} '
                f'Q {x0 - bulge:.2f} {cy:.2f} {x0:.2f} {cy - h:.2f} Z" '
                f'fill="{tk["lens"]}" fill-opacity="0.22" stroke="{tk["lens"]}" stroke-width="2"/>'
            )
        else:
            svg.append(
                f'<path d="M {x0 - 6:.2f} {cy - h:.2f} L {x0 + 6:.2f} {cy - h:.2f} '
                f'Q {x0 + 1:.2f} {cy:.2f} {x0 + 6:.2f} {cy + h:.2f} L {x0 - 6:.2f} {cy + h:.2f} '
                f'Q {x0 - 1:.2f} {cy:.2f} {x0 - 6:.2f} {cy - h:.2f} Z" '
                f'fill="{tk["lens"]}" fill-opacity="0.22" stroke="{tk["lens"]}" stroke-width="2"/>'
            )
        spec = f"f={float(f):g}mm" if f is not None else "lens"
        svg.append(f'<text x="{x0:.2f}" y="{cy - h - 18 + label_y_offset:.2f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="{tk["text"]}">{escape(name[:16])}</text>')
        svg.append(f'<text x="{x0:.2f}" y="{cy - h - 6 + label_y_offset:.2f}" text-anchor="middle" font-size="9.5" fill="{tk["muted"]}">{escape(spec)}</text>')
        return

    if kind == "thick_lens":
        w = max(x1 - x0, 10.0)
        rx0, rx1 = cx - w / 2.0, cx + w / 2.0
        r1 = el.get("front_radius_mm")
        r2 = el.get("back_radius_mm")
        s1 = 0.0 if r1 is None else (-7.0 if float(r1) > 0 else 7.0)
        s2 = 0.0 if r2 is None else (-7.0 if float(r2) > 0 else 7.0)
        svg.append(
            f'<path d="M {rx0:.2f} {cy - h * 0.82:.2f} Q {rx0 + s1:.2f} {cy:.2f} {rx0:.2f} {cy + h * 0.82:.2f} '
            f'L {rx1:.2f} {cy + h * 0.82:.2f} Q {rx1 + s2:.2f} {cy:.2f} {rx1:.2f} {cy - h * 0.82:.2f} Z" '
            f'fill="{tk["lens"]}" fill-opacity="0.28" stroke="{tk["lens"]}" stroke-width="1.8"/>'
        )
        n = el.get("n")
        spec = f"n={float(n):.3g} · {float(el.get('length_mm') or 0):g}mm" if n else "thick"
        svg.append(f'<text x="{cx:.2f}" y="{cy - h * 0.82 - 18 + label_y_offset:.2f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="{tk["text"]}">{escape(name[:16])}</text>')
        svg.append(f'<text x="{cx:.2f}" y="{cy - h * 0.82 - 6 + label_y_offset:.2f}" text-anchor="middle" font-size="9.5" fill="{tk["muted"]}">{escape(spec)}</text>')
        return

    if kind == "grin":
        w = max(x1 - x0, 10.0)
        rx0 = cx - w / 2.0
        svg.append(
            f'<rect x="{rx0:.2f}" y="{cy - h * 0.72:.2f}" width="{w:.2f}" height="{h * 1.44:.2f}" '
            f'rx="3" fill="{tk["grin_fill"]}" fill-opacity="0.65" stroke="{tk["grin_stroke"]}" stroke-width="1.6"/>'
        )
        spec = f"GRIN g={float(el.get('gradient_per_mm') or 0):.3g}"
        svg.append(f'<text x="{cx:.2f}" y="{cy - h * 0.72 - 18 + label_y_offset:.2f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="{tk["text"]}">{escape(name[:16])}</text>')
        svg.append(f'<text x="{cx:.2f}" y="{cy - h * 0.72 - 6 + label_y_offset:.2f}" text-anchor="middle" font-size="9.5" fill="{tk["muted"]}">{escape(spec)}</text>')
        return

    # matrix / registered / fallback
    w = max(x1 - x0, 8.0)
    rx0 = cx - w / 2.0
    svg.append(
        f'<rect x="{rx0:.2f}" y="{cy - h * 0.7:.2f}" width="{w:.2f}" height="{h * 1.4:.2f}" '
        f'rx="2" fill="{tk["badge_bg"]}" stroke="{tk["axis"]}" stroke-width="1.4" stroke-dasharray="4 2"/>'
    )
    svg.append(f'<text x="{cx:.2f}" y="{cy - h * 0.7 - 10 + label_y_offset:.2f}" text-anchor="middle" font-size="10" fill="{tk["text"]}">{escape(name[:16])}</text>')


def _draw_aperture(svg: list[str], x: float, cy: float, half_h: float, tk: dict, label: str | None):
    gap = half_h * 0.34
    top = cy - half_h * 0.92
    bot = cy + half_h * 0.92
    svg.append(f'<line x1="{x:.2f}" y1="{top:.2f}" x2="{x:.2f}" y2="{cy - gap:.2f}" stroke="{tk["aperture"]}" stroke-width="3.2"/>')
    svg.append(f'<line x1="{x - 5:.2f}" y1="{cy - gap:.2f}" x2="{x + 5:.2f}" y2="{cy - gap:.2f}" stroke="{tk["aperture"]}" stroke-width="2.2"/>')
    svg.append(f'<line x1="{x:.2f}" y1="{cy + gap:.2f}" x2="{x:.2f}" y2="{bot:.2f}" stroke="{tk["aperture"]}" stroke-width="3.2"/>')
    svg.append(f'<line x1="{x - 5:.2f}" y1="{cy + gap:.2f}" x2="{x + 5:.2f}" y2="{cy + gap:.2f}" stroke="{tk["aperture"]}" stroke-width="2.2"/>')
    if label:
        svg.append(f'<text x="{x:.2f}" y="{top - 6:.2f}" text-anchor="middle" font-size="10" fill="{tk["aperture"]}">{escape(label[:14])}</text>')


def _beam_ribbon_segments(points: list[tuple[float, float]], breaks: set[int]) -> list[list[tuple[float, float]]]:
    segs, cur = [], []
    for i, pt in enumerate(points):
        if i in breaks and cur:
            segs.append(cur)
            cur = []
        cur.append(pt)
    if cur:
        segs.append(cur)
    return segs


# =============================================================================
# Shared helpers for the v2 layout / profile / overview renderers
# =============================================================================
FONT_STACK = "'Microsoft YaHei','PingFang SC','Noto Sans CJK SC','Source Han Sans SC','Segoe UI',system-ui,sans-serif"

_I18N = {
    "zh": {
        "single_pass": "单程光路", "standing_wave": "驻波谐振腔", "ring": "环形腔",
        "stable": "稳定 (T/S)", "unstable": "不稳定", "pending": "待定",
        "flat": "平面", "waist": "束腰", "aperture": "光阑",
        "axis_note": "轴向为分段压缩示意，实际间距以尺寸标注为准；横向光束半径已放大",
        "radius": "光束 1/e² 半径 w", "diameter": "直径 2w", "z_axis": "展开轴向位置 z (mm)",
        "profile": "光束半径分布 w(z)", "tangential": "切向 T", "sagittal": "弧矢 S",
        "ts_equal": "T = S（无像散）", "beam": "1/e² 光束包络", "core": "90% 强度核心",
        "medium": "介质", "output": "输出端",
    },
    "en": {
        "single_pass": "Single pass", "standing_wave": "Standing-wave cavity", "ring": "Ring cavity",
        "stable": "Stable (T/S)", "unstable": "Unstable", "pending": "Pending",
        "flat": "Flat", "waist": "Waist", "aperture": "Aperture",
        "axis_note": "Axial scale compressed piecewise; dimension labels give true spacing; beam radius magnified",
        "radius": "1/e² beam radius w", "diameter": "Diameter 2w", "z_axis": "Unfolded axial position z (mm)",
        "profile": "Beam radius w(z)", "tangential": "Tangential T", "sagittal": "Sagittal S",
        "ts_equal": "T = S (no astigmatism)", "beam": "1/e² envelope", "core": "90% intensity core",
        "medium": "Medium", "output": "Output",
    },
}

CORE90 = math.sqrt(-math.log(0.9) / 2.0)  # radius containing the 90%-of-peak intensity core, relative to w


def _t(lang: str, key: str) -> str:
    return _I18N.get(lang if lang in _I18N else "zh", _I18N["zh"]).get(key, key)


def _text_width(text: str, font_size: float) -> float:
    """Rough rendered width estimate (px) that treats CJK glyphs as full-width."""
    units = 0.0
    for ch in str(text):
        units += 1.0 if ord(ch) > 0x2E80 else (0.36 if ch in " .,:;|il1()[]" else 0.58)
    return units * font_size


def _display_name(el: dict, limit: int = 20) -> str:
    name = str(el.get("name") or el.get("kind") or "").replace("_", " ").strip()
    return name if len(name) <= limit else name[: limit - 1] + "…"


def _is_medium(el: dict) -> bool:
    kind = el.get("kind")
    if kind in {"thick_lens", "grin"}:
        return True
    if kind != "space":
        return False
    n = el.get("n")
    try:
        return (n is not None and float(n) > 1.0005) or bool(el.get("medium_role"))
    except (TypeError, ValueError):
        return bool(el.get("medium_role"))


def _element_spec(el: dict, lang: str) -> str:
    kind = el.get("kind", "")
    length = float(el.get("length_mm") or 0.0)
    if kind == "mirror":
        R = el.get("radius_mm")
        spec = _t(lang, "flat") if R is None else f"R={float(R):g} mm"
        aoi = float(el.get("aoi_deg") or 0.0)
        return spec + (f" @{aoi:g}°" if aoi else "")
    if kind == "lens":
        f = el.get("focal_mm")
        return f"f={float(f):g} mm" if f is not None else "lens"
    if kind == "thick_lens":
        n = el.get("n")
        return (f"n={float(n):.4g} · " if n else "") + f"{length:g} mm"
    if kind == "grin":
        return f"GRIN g={float(el.get('gradient_per_mm') or 0):.3g} · {length:g} mm"
    if kind == "space":
        n = el.get("n")
        return (f"n={float(n):.4g} · " if n else "") + f"{length:g} mm"
    return "ABCD"


def _radius_unit(r_max_mm: float) -> tuple[float, str]:
    return (1000.0, "µm") if r_max_mm < 2.0 else (1.0, "mm")


def _nice_ticks(lo: float, hi: float, target: int = 6) -> list[float]:
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        return [lo]
    raw = (hi - lo) / max(1, target)
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.ceil(lo / step - 1e-9) * step
    ticks, v = [], start
    while v <= hi + 1e-9 * step:
        ticks.append(round(v, 10))
        v += step
    return ticks


def _visual_breakpoints(placed: list[tuple[dict, float, float]], z_min: float, z_max: float, total_px: float,
                        medium_px: float = 46.0, space_px: float = 30.0) -> tuple[np.ndarray, np.ndarray, bool]:
    """Piecewise axial map z -> x giving every finite element a legible minimum width.

    Long air gaps stay proportional among themselves while short crystals, lenses and
    gaps are expanded, so thin parts never collapse into overlapping glyphs. Returns
    (z_breaks, x_breaks, compressed_flag)."""
    segs: list[tuple[float, float, float]] = []
    first = min((za for _, za, _ in placed), default=z_min)
    last = max((zb for _, _, zb in placed), default=z_max)
    if z_min < first - 1e-9:
        segs.append((z_min, first, 22.0))
    for el, za, zb in placed:
        if zb - za > 1e-12:
            segs.append((za, zb, medium_px if _is_medium(el) else space_px))
    if z_max > last + 1e-9:
        segs.append((last, z_max, 22.0))
    total = z_max - z_min
    if not segs or total <= 0:
        return np.array([z_min, z_max]), np.array([0.0, total_px]), False
    lengths = np.array([b - a for a, b, _ in segs])
    mins = np.array([m for _, _, m in segs])
    if mins.sum() >= total_px:
        mins = mins * (0.92 * total_px / mins.sum())
    px = np.maximum(mins, lengths / total * total_px)
    for _ in range(12):
        free = px > mins + 1e-9
        fixed = px[~free].sum()
        prop = lengths[free].sum()
        if not free.any() or prop <= 0:
            break
        new_free = np.maximum(mins[free], lengths[free] / prop * (total_px - fixed))
        px[free] = new_free
        if abs(px.sum() - total_px) < 0.25:
            break
    px *= total_px / px.sum()
    z_breaks = np.concatenate([[segs[0][0]], [b for _, b, _ in segs]])
    x_breaks = np.concatenate([[0.0], np.cumsum(px)])
    linear = lengths / total * total_px
    compressed = bool(np.any(np.abs(px - linear) > 0.15 * np.maximum(linear, 1.0)))
    return z_breaks, x_breaks, compressed


def _place_levels(items: list[tuple[float, float]], levels: int, gap: float = 6.0) -> list[int]:
    """Greedy interval packing: items are (center_x, width); returns a level per item."""
    occupied: list[list[tuple[float, float]]] = [[] for _ in range(levels)]
    out = []
    for cx, w in items:
        a, b = cx - w / 2.0 - gap, cx + w / 2.0 + gap
        chosen = levels - 1
        for lv in range(levels):
            if all(b <= oa or a >= ob for oa, ob in occupied[lv]):
                chosen = lv
                break
        occupied[chosen].append((a, b))
        out.append(chosen)
    return out


def _layout_model(project: dict, analysis: dict) -> dict | None:
    system = project.get("system") or analysis.get("system") or {}
    elements = system.get("elements") or []
    if not elements:
        return None
    mode = analysis.get("mode") or system.get("mode") or "single_pass"
    planes = analysis.get("planes") or {}
    t_plane = planes.get("tangential") or {}
    s_plane = planes.get("sagittal") or {}
    t_pts = [(float(p["z_mm"]), float(p["radius_mm"])) for p in (t_plane.get("samples") or []) if p.get("radius_mm") is not None]
    s_pts = [(float(p["z_mm"]), float(p["radius_mm"])) for p in (s_plane.get("samples") or []) if p.get("radius_mm") is not None]
    placed = _element_positions(elements)
    z_min = 0.0
    z_max = max((zb for _, _, zb in placed), default=1.0)
    incident = []
    inc_by_uid = {p.get("uid"): p for p in (project.get("incident_paths") or [])}
    for path in (analysis.get("sections") or {}).get("paths") or []:
        prof = ((path.get("axes") or {}).get("tangential") or {}).get("profile") or []
        pts = [(float(z), float(r)) for z, r in prof if isinstance(z, (int, float)) and isinstance(r, (int, float))]
        if len(pts) >= 2:
            inc = inc_by_uid.get(path.get("uid"), {})
            incident.append((inc.get("name") or path.get("uid") or "path", inc.get("wavelength_nm"), pts))
            z_min = min(z_min, min(z for z, _ in pts))
            z_max = max(z_max, max(z for z, _ in pts))
    if z_max <= z_min:
        z_max = z_min + 1.0
    all_r = [r for _, r in t_pts + s_pts] + [r for _, _, pts in incident for _, r in pts]
    r_max = max(all_r) if all_r else 1.0
    r_beam = max([r for _, r in t_pts + s_pts] or [1.0])
    ap_r = 0.0
    for el in elements:
        ap = el.get("clear_aperture")
        if isinstance(ap, dict) and ap.get("width_mm"):
            a = 0.5 * float(ap["width_mm"])
            if a <= 2.5 * r_beam:  # only openings that can actually clip/shape the beam set the drawing scale
                ap_r = max(ap_r, a)
    r_ref = max(r_max if r_max > 0 else 1.0, 0.78 * ap_r)
    s_distinct = bool(s_pts) and (len(s_pts) != len(t_pts) or any(abs(a[1] - b[1]) > 1e-9 * max(1.0, a[1]) for a, b in zip(t_pts, s_pts)))
    return {
        "elements": elements, "placed": placed, "mode": mode,
        "is_cavity": mode in {"standing_wave", "ring"},
        "wl": analysis.get("wavelength_nm") or system.get("wavelength_nm"),
        "t_plane": t_plane, "s_plane": s_plane, "t_pts": t_pts, "s_pts": s_pts,
        "t_breaks": set(t_plane.get("profile_breaks") or []), "s_breaks": set(s_plane.get("profile_breaks") or []),
        "s_distinct": s_distinct, "incident": incident,
        "z_min": z_min, "z_max": z_max, "r_max": r_max if r_max > 0 else 1.0,
        "r_ref": r_ref,  # keeps beam-limiting apertures inside the drawing; ignores substrate-size openings
        "stable": analysis.get("stable_both_planes"), "status": analysis.get("status", "completed"),
    }


def _summary_line(model: dict, lang: str) -> str:
    parts = [_t(lang, model["mode"])]
    if model["wl"]:
        parts.append(f"λ = {float(model['wl']):g} nm")
    if model["is_cavity"]:
        st = model["stable"]
        parts.append(_t(lang, "stable") if st else (_t(lang, "unstable") if st is False else _t(lang, "pending")))
        m = model["t_plane"].get("m")
        if isinstance(m, (int, float)) and math.isfinite(m):
            parts.append(f"m = {m:.4f}")
            if model["mode"] == "standing_wave":
                parts.append(f"g1·g2 = {(m + 1.0) / 2.0:.4f}")
    return " · ".join(parts)


def _profile_markers(model: dict, analysis: dict, max_markers: int = 12) -> list[dict]:
    """Element-exit radii (deduplicated by z) + waists + fill-in samples for readable w(z) callouts."""
    t_plane = model["t_plane"]
    pts = model["t_pts"]
    if not pts:
        return []
    zs = np.array([z for z, _ in pts])
    rs = np.array([r for _, r in pts])
    markers: dict[float, dict] = {}
    entries = t_plane.get("elements") or []
    if entries and entries[0].get("z_mm") is not None:
        z0 = float(entries[0]["z_mm"])
        markers[round(z0, 6)] = {"z": z0, "r": float(entries[0].get("radius_mm") or np.interp(z0, zs, rs)),
                                 "name": entries[0].get("name"), "kind": "start"}
    for e in entries:
        if e.get("z_mm") is None or e.get("radius_mm") is None:
            continue
        key = round(float(e["z_mm"]), 6)
        markers[key] = {"z": float(e["z_mm"]), "r": float(e["radius_mm"]), "name": e.get("name"), "kind": "element"}
    for w in t_plane.get("waists") or []:
        if w.get("z_mm") is None or w.get("radius_mm") is None:
            continue
        key = round(float(w["z_mm"]), 6)
        markers[key] = {"z": float(w["z_mm"]), "r": float(w["radius_mm"]), "name": w.get("segment"), "kind": "waist"}
    span = zs.max() - zs.min()
    if len(markers) < 6 and span > 0:
        for frac in np.linspace(0.0, 1.0, 7)[1:-1]:
            z = zs.min() + frac * span
            if all(abs(z - m["z"]) > 0.06 * span for m in markers.values()):
                markers[round(z, 6)] = {"z": z, "r": float(np.interp(z, zs, rs)), "name": None, "kind": "sample"}
    out = sorted(markers.values(), key=lambda m: m["z"])
    rank = {"waist": 0, "start": 1, "element": 2, "sample": 3}
    merged: list[dict] = []
    for m in out:
        if merged and span > 0 and abs(m["z"] - merged[-1]["z"]) < 0.035 * span \
                and abs(m["r"] - merged[-1]["r"]) <= 0.002 * max(abs(m["r"]), 1e-12):
            if rank.get(m["kind"], 3) < rank.get(merged[-1]["kind"], 3):
                merged[-1] = m
            continue
        merged.append(m)
    out = merged
    if len(out) > max_markers:
        keep = {0, len(out) - 1} | {i for i, m in enumerate(out) if m["kind"] == "waist"}
        step = max(1, len(out) // max_markers)
        keep |= set(range(0, len(out), step))
        out = [m for i, m in enumerate(out) if i in keep][:max_markers]
    return out


# =============================================================================
# 1. Entity Optical Bench Layout Schematic (layout.svg) — v2
# =============================================================================
def _glyph_v2(svg: list[str], el: dict, idx: int, n_el: int, x0: float, x1: float, cy: float, half_h: float,
              tk: dict, beam_scale: float, lang: str) -> tuple[float, str | None]:
    """Draw one element glyph; returns (glyph_top_y, optional aperture caption)."""
    kind = el.get("kind", "")
    cx = 0.5 * (x0 + x1)
    h = half_h * 0.86
    ap_caption = None
    top_y = cy - h
    if kind == "space":
        if _is_medium(el) and x1 - x0 > 0:
            mh = h * 0.80
            svg.append(f'<rect x="{x0:.2f}" y="{cy - mh:.2f}" width="{x1 - x0:.2f}" height="{2 * mh:.2f}" rx="4" '
                       f'fill="{tk["crystal_fill"]}" fill-opacity="0.75" stroke="{tk["crystal_stroke"]}" stroke-width="1.7"/>')
            top_y = cy - mh
        else:
            top_y = None
    elif kind == "mirror":
        R = el.get("radius_mm")
        sag = 0.0 if R is None else (12.0 if float(R) > 0 else -12.0)
        if idx == 0 and n_el > 1:
            sag = -sag  # first end mirror faces +z
        if abs(sag) < 0.1:
            svg.append(f'<line x1="{x0:.2f}" y1="{cy - h:.2f}" x2="{x0:.2f}" y2="{cy + h:.2f}" stroke="{tk["mirror"]}" stroke-width="3.6" stroke-linecap="round"/>')
            back = 1 if idx == 0 else (-1 if idx == n_el - 1 else 1)
            for k in range(-4, 5):
                yk = cy + k * (h / 5.0)
                svg.append(f'<line x1="{x0 - back * 2:.2f}" y1="{yk:.2f}" x2="{x0 - back * 8:.2f}" y2="{yk - 5:.2f}" stroke="{tk["mirror_back"]}" stroke-width="1"/>')
        else:
            e = x0 - sag * 0.35
            svg.append(f'<path d="M {e:.2f} {cy - h:.2f} Q {x0 + sag:.2f} {cy:.2f} {e:.2f} {cy + h:.2f}" fill="none" stroke="{tk["mirror"]}" stroke-width="3.6" stroke-linecap="round"/>')
            off = 4.0 if sag > 0 else -4.0
            svg.append(f'<path d="M {e + off:.2f} {cy - h:.2f} Q {x0 + sag + off:.2f} {cy:.2f} {e + off:.2f} {cy + h:.2f}" fill="none" stroke="{tk["mirror_back"]}" stroke-width="1.2" stroke-dasharray="3 3"/>')
    elif kind == "lens":
        f = el.get("focal_mm")
        if f is None or float(f) >= 0:
            svg.append(f'<path d="M {x0:.2f} {cy - h:.2f} Q {x0 + 11:.2f} {cy:.2f} {x0:.2f} {cy + h:.2f} Q {x0 - 11:.2f} {cy:.2f} {x0:.2f} {cy - h:.2f} Z" '
                       f'fill="{tk["lens"]}" fill-opacity="0.24" stroke="{tk["lens"]}" stroke-width="2"/>')
        else:
            svg.append(f'<path d="M {x0 - 7:.2f} {cy - h:.2f} L {x0 + 7:.2f} {cy - h:.2f} Q {x0 + 1:.2f} {cy:.2f} {x0 + 7:.2f} {cy + h:.2f} '
                       f'L {x0 - 7:.2f} {cy + h:.2f} Q {x0 - 1:.2f} {cy:.2f} {x0 - 7:.2f} {cy - h:.2f} Z" '
                       f'fill="{tk["lens"]}" fill-opacity="0.24" stroke="{tk["lens"]}" stroke-width="2"/>')
    elif kind == "thick_lens":
        w = max(x1 - x0, 12.0)
        rx0, rx1 = cx - w / 2.0, cx + w / 2.0
        r1, r2 = el.get("front_radius_mm"), el.get("back_radius_mm")
        s1 = 0.0 if r1 is None else (-9.0 if float(r1) > 0 else 9.0)
        s2 = 0.0 if r2 is None else (-9.0 if float(r2) > 0 else 9.0)
        hh = h * 0.82
        svg.append(f'<path d="M {rx0:.2f} {cy - hh:.2f} Q {rx0 + s1:.2f} {cy:.2f} {rx0:.2f} {cy + hh:.2f} '
                   f'L {rx1:.2f} {cy + hh:.2f} Q {rx1 + s2:.2f} {cy:.2f} {rx1:.2f} {cy - hh:.2f} Z" '
                   f'fill="{tk["lens"]}" fill-opacity="0.30" stroke="{tk["lens"]}" stroke-width="1.8"/>')
        top_y = cy - hh
    elif kind == "grin":
        hh = h * 0.78
        svg.append(f'<rect x="{x0:.2f}" y="{cy - hh:.2f}" width="{max(x1 - x0, 10):.2f}" height="{2 * hh:.2f}" rx="3" '
                   f'fill="{tk["grin_fill"]}" fill-opacity="0.75" stroke="{tk["grin_stroke"]}" stroke-width="1.7"/>')
        top_y = cy - hh
    else:
        hh = h * 0.7
        w = max(x1 - x0, 10.0)
        svg.append(f'<rect x="{cx - w / 2:.2f}" y="{cy - hh:.2f}" width="{w:.2f}" height="{2 * hh:.2f}" rx="2" '
                   f'fill="{tk["badge_bg"]}" stroke="{tk["axis"]}" stroke-width="1.4" stroke-dasharray="4 2"/>')
        top_y = cy - hh
    ap = el.get("clear_aperture")
    if isinstance(ap, dict) and ap.get("width_mm"):
        gap = max(6.0, 0.5 * float(ap["width_mm"]) * beam_scale)
        top, bot = cy - half_h * 0.98, cy + half_h * 0.98
        if gap < half_h * 0.92:
            for ya, yb in ((top, cy - gap), (cy + gap, bot)):
                svg.append(f'<rect x="{x0 - 2.5:.2f}" y="{min(ya, yb):.2f}" width="5" height="{abs(yb - ya):.2f}" fill="{tk["aperture"]}"/>')
            ap_caption = f'{_t(lang, "aperture")} Ø{float(ap["width_mm"]):g} mm'
    return (top_y if top_y is not None else cy - h), ap_caption


def render_optical_layout(project: dict, analysis: dict, *, theme: str = "light", title: str | None = None,
                          lang: str = "zh") -> str | None:
    """Render an unfolded optical bench schematic with legible (piecewise-compressed) axial spacing,
    collision-free labels, true-scale aperture openings, dimension lines and µm beam callouts."""
    model = _layout_model(project, analysis)
    if model is None:
        return None
    tk = theme_tokens(theme)
    placed, n_el = model["placed"], len(model["placed"])
    W, H = 1180, 500
    left, right = 74, W - 54
    cy, half_h = 262.0, 74.0
    zb, xb, compressed = _visual_breakpoints(placed, model["z_min"], model["z_max"], right - left)

    def xz(z: float) -> float:
        return left + float(np.interp(z, zb, xb))

    r_max = model["r_max"]
    beam_scale = half_h * 0.66 / model["r_ref"]
    unit_k, unit = _radius_unit(r_max)
    beam_col = wavelength_color(model["wl"], theme=theme)
    s_col = "#c084fc" if theme == "dark" else "#7c3aed"
    heading = title or project.get("title") or "BeamWeft Optical Layout"

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-labelledby="title desc" font-family="{FONT_STACK}">',
        f'<title id="title">{escape(heading)}</title>',
        f'<desc id="desc">{escape(_summary_line(model, lang))}</desc>',
        f'<rect width="{W}" height="{H}" rx="14" fill="{tk["bg"]}"/>',
        f'<rect x="16" y="66" width="{W - 32}" height="{H - 112}" rx="10" fill="{tk["panel"]}" stroke="{tk["border"]}"/>',
        f'<text x="28" y="34" font-size="19" font-weight="700" fill="{tk["text"]}">{escape(heading[:70])}</text>',
        f'<text x="28" y="55" font-size="12.5" fill="{tk["muted"]}">{escape(_summary_line(model, lang))}</text>',
    ]
    # Legend
    lx = W - 420
    svg.append(f'<rect x="{lx}" y="18" width="396" height="36" rx="7" fill="{tk["badge_bg"]}" stroke="{tk["border"]}"/>')
    svg.append(f'<rect x="{lx + 12}" y="29" width="24" height="14" rx="2" fill="{beam_col}" fill-opacity="0.30" stroke="{beam_col}"/>')
    svg.append(f'<text x="{lx + 42}" y="40" font-size="11.5" fill="{tk["text"]}">{escape(_t(lang, "beam"))}</text>')
    svg.append(f'<rect x="{lx + 150}" y="32" width="24" height="8" rx="2" fill="{beam_col}" fill-opacity="0.65"/>')
    svg.append(f'<text x="{lx + 180}" y="40" font-size="11.5" fill="{tk["text"]}">{escape(_t(lang, "core"))}</text>')
    svg.append(f'<circle cx="{lx + 300}" cy="36" r="4" fill="{tk["waist"]}"/>')
    svg.append(f'<text x="{lx + 310}" y="40" font-size="11.5" fill="{tk["text"]}">{escape(_t(lang, "waist"))}</text>')
    if model["s_distinct"]:
        svg.append(f'<line x1="{lx + 346}" y1="36" x2="{lx + 366}" y2="36" stroke="{s_col}" stroke-width="2" stroke-dasharray="5 3"/>')
        svg.append(f'<text x="{lx + 370}" y="40" font-size="11.5" fill="{tk["text"]}">S</text>')

    # Medium region tint behind beams
    svg.append(f'<line x1="{left - 20}" y1="{cy:.2f}" x2="{right + 14}" y2="{cy:.2f}" stroke="{tk["grid"]}" stroke-width="1.2" stroke-dasharray="7 4"/>')

    def ribbon(pts, color, fill_op, stroke_w, dashed=False, core=False, breaks=frozenset()):
        for seg in _beam_ribbon_segments(pts, set(breaks)):
            if len(seg) < 2:
                continue
            up = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {cy - r * beam_scale:.2f}" for j, (z, r) in enumerate(seg))
            lo_rev = " ".join(f"L {xz(z):.2f} {cy + r * beam_scale:.2f}" for z, r in reversed(seg))
            lo = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {cy + r * beam_scale:.2f}" for j, (z, r) in enumerate(seg))
            dash = ' stroke-dasharray="5 3"' if dashed else ""
            if fill_op > 0:
                svg.append(f'<path d="{up} {lo_rev} Z" fill="{color}" fill-opacity="{fill_op}" stroke="none"/>')
            if core:
                cu = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {cy - r * CORE90 * beam_scale:.2f}" for j, (z, r) in enumerate(seg))
                cl = " ".join(f"L {xz(z):.2f} {cy + r * CORE90 * beam_scale:.2f}" for z, r in reversed(seg))
                svg.append(f'<path d="{cu} {cl} Z" fill="{color}" fill-opacity="0.55" stroke="none"/>')
            svg.append(f'<path d="{up}" fill="none" stroke="{color}" stroke-width="{stroke_w}"{dash}/>')
            svg.append(f'<path d="{lo}" fill="none" stroke="{color}" stroke-width="{stroke_w}"{dash}/>')

    for iname, iwl, pts in model["incident"]:
        icol = wavelength_color(iwl, theme=theme)
        ribbon(pts, icol, 0.16, 1.7)
        zp, rp = pts[len(pts) // 2]
        tag = f"{iname} ({float(iwl):g} nm)" if iwl else str(iname)
        svg.append(f'<text x="{xz(zp):.2f}" y="{cy + rp * beam_scale + 15:.2f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="{icol}">{escape(tag[:26])}</text>')
    ribbon(model["t_pts"], beam_col, 0.24 if theme == "dark" else 0.22, 2.2, core=True, breaks=model["t_breaks"])
    if model["s_distinct"]:
        ribbon(model["s_pts"], s_col, 0.0, 1.6, dashed=True, breaks=model["s_breaks"])

    # Glyphs + label requests
    label_req = []
    for idx, (el, za, zb_) in enumerate(placed):
        x0, x1 = xz(za), xz(zb_)
        top_y, ap_caption = _glyph_v2(svg, el, idx, n_el, x0, x1, cy, half_h, tk, beam_scale, lang)
        kind = el.get("kind")
        if kind != "space" or _is_medium(el):
            lines = [_display_name(el), _element_spec(el, lang)]
            label_req.append(((x0 + x1) / 2.0 if x1 > x0 else x0, top_y, lines, tk["text"]))
        if ap_caption:
            label_req.append((x0, cy - half_h * 0.98, [ap_caption], tk["aperture"]))

    # Collision-free label placement (stacked levels above the bench, with leader lines)
    fs1, fs2 = 11.0, 10.0
    widths = [max(_text_width(lines[0], fs1), _text_width(lines[-1], fs2)) + 14 for _, _, lines, _ in label_req]
    levels = _place_levels([(x, w) for (x, _, _, _), w in zip(label_req, widths)], levels=4, gap=5)
    box_h_full, box_h_one, base = 34.0, 20.0, cy - half_h - 12.0
    for (x, gtop, lines, col), lv in zip(label_req, levels):
        svg.append(f'<line x1="{x:.2f}" y1="{gtop - 2:.2f}" x2="{x:.2f}" y2="{base - lv * 38.0:.2f}" stroke="{tk["axis"]}" stroke-width="0.9" stroke-dasharray="2 2"/>')
    for (x, gtop, lines, col), w, lv in zip(label_req, widths, levels):
        bh = box_h_full if len(lines) > 1 else box_h_one
        bottom = base - lv * 38.0
        top = bottom - bh
        bx = min(max(x - w / 2.0, 20.0), W - 20.0 - w)
        svg.append(f'<rect x="{bx:.2f}" y="{top:.2f}" width="{w:.2f}" height="{bh:.2f}" rx="5" fill="{tk["panel"]}" fill-opacity="0.96" stroke="{tk["border"]}"/>')
        svg.append(f'<text x="{bx + w / 2:.2f}" y="{top + 14:.2f}" text-anchor="middle" font-size="{fs1}" font-weight="650" fill="{col}">{escape(lines[0])}</text>')
        if len(lines) > 1:
            svg.append(f'<text x="{bx + w / 2:.2f}" y="{top + 28:.2f}" text-anchor="middle" font-size="{fs2}" fill="{tk["muted"]}">{escape(lines[1])}</text>')

    # Observation planes
    uid_start = {el.get("uid"): za for el, za, _ in placed if el.get("uid")}
    for plane in project.get("observation_planes") or []:
        zp = None
        if plane.get("position_reference") == "fixed_z" and plane.get("z_mm") is not None:
            zp = float(plane["z_mm"])
        elif plane.get("target_uid") in uid_start:
            zp = uid_start[plane["target_uid"]] + float(plane.get("depth_mm") or 0.0)
        if zp is not None and model["z_min"] - 1e-6 <= zp <= model["z_max"] + 1e-6:
            xp = xz(zp)
            svg.append(f'<line x1="{xp:.2f}" y1="{cy - half_h:.2f}" x2="{xp:.2f}" y2="{cy + half_h:.2f}" stroke="{tk["plane"]}" stroke-width="1.4" stroke-dasharray="4 3"/>')
            svg.append(f'<text x="{xp:.2f}" y="{cy + half_h + 12:.2f}" text-anchor="middle" font-size="10" fill="{tk["plane"]}">{escape(str(plane.get("name") or plane.get("uid"))[:16])}</text>')

    # Beam radius callouts: waists + start/end of the primary path (in µm when small)
    pts = model["t_pts"]
    callouts = []
    for w in (model["t_plane"].get("waists") or [])[:4]:
        if w.get("z_mm") is not None and w.get("radius_mm") is not None:
            callouts.append((float(w["z_mm"]), float(w["radius_mm"]), f'{_t(lang, "waist")} {float(w["radius_mm"]) * unit_k:.4g} {unit}', True))
    if pts:
        for z, r in (pts[0], pts[-1]):
            if all(abs(z - c[0]) > 1e-6 for c in callouts):
                callouts.append((z, r, f"w = {r * unit_k:.4g} {unit}", False))
    call_y = cy + half_h + 16
    for z, r, txt, is_waist in callouts:
        xw = xz(z)
        yb = call_y - 15
        if is_waist:
            svg.append(f'<circle cx="{xw:.2f}" cy="{cy:.2f}" r="4.2" fill="{tk["waist"]}" stroke="{tk["panel"]}" stroke-width="1.5"/>')
        anchor = "start" if xw < left + 40 else ("end" if xw > right - 40 else "middle")
        dx = 6 if anchor == "start" else (-6 if anchor == "end" else 0)
        svg.append(f'<text x="{xw + dx:.2f}" y="{yb + 15:.2f}" text-anchor="{anchor}" font-size="11" font-weight="650" fill="{tk["waist"]}">{escape(txt)}</text>')

    # Dimension lines (true lengths) for every finite segment
    dim_y = cy + half_h + 48
    dims = [(xz(za), xz(zb_), f"{zb_ - za:g} mm") for el, za, zb_ in placed if zb_ - za > 1e-9]
    dim_levels = _place_levels([((a + b) / 2, _text_width(t, 10.5) + 6) for a, b, t in dims], levels=2, gap=3)
    for (a, b, txt), lv in zip(dims, dim_levels):
        y = dim_y + lv * 24
        svg.append(f'<line x1="{a:.2f}" y1="{y - 9:.2f}" x2="{a:.2f}" y2="{y + 4:.2f}" stroke="{tk["axis"]}" stroke-width="0.9"/>')
        svg.append(f'<line x1="{b:.2f}" y1="{y - 9:.2f}" x2="{b:.2f}" y2="{y + 4:.2f}" stroke="{tk["axis"]}" stroke-width="0.9"/>')
        svg.append(f'<line x1="{a + 2:.2f}" y1="{y:.2f}" x2="{b - 2:.2f}" y2="{y:.2f}" stroke="{tk["axis"]}" stroke-width="1.1"/>')
        svg.append(f'<path d="M {a + 2:.2f} {y:.2f} l 5 -3 v 6 Z M {b - 2:.2f} {y:.2f} l -5 -3 v 6 Z" fill="{tk["axis"]}"/>')
        svg.append(f'<text x="{(a + b) / 2:.2f}" y="{y + 15:.2f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="{tk["text"]}">{escape(txt)}</text>')

    note = _t(lang, "axis_note") if compressed else _t(lang, "z_axis")
    t_out = (model["t_plane"].get("output") or {}).get("radius_mm")
    s_out = (model["s_plane"].get("output") or {}).get("radius_mm")
    stats = f"w_out (T/S) = {_fmt(None if t_out is None else t_out * unit_k)} / {_fmt(None if s_out is None else s_out * unit_k)} {unit}"
    svg.append(f'<text x="28" y="{H - 16}" font-size="11.5" fill="{tk["muted"]}">{escape(note)}</text>')
    svg.append(f'<text x="{W - 28}" y="{H - 16}" text-anchor="end" font-size="11.5" fill="{tk["muted"]}">{escape(stats)}</text>')
    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 2. Quantitative Beam Radius Profile (profile.svg) — v2
# =============================================================================
def render_profile(title: str, result: dict, *, theme: str = "light", lang: str = "zh") -> str | None:
    """True-scale w(z) chart with auto-tight radius axis, element guides, medium shading,
    collision-free z/w callouts and a secondary diameter axis."""
    model = _layout_model({"system": result.get("system") or {}}, result) if (result.get("system") or {}).get("elements") else None
    planes = result.get("planes") or {}
    if model is None:
        t_plane = planes.get("tangential") or {}
        s_plane = planes.get("sagittal") or {}
        t_pts = [(float(p["z_mm"]), float(p["radius_mm"])) for p in (t_plane.get("samples") or []) if p.get("radius_mm") is not None]
        s_pts = [(float(p["z_mm"]), float(p["radius_mm"])) for p in (s_plane.get("samples") or []) if p.get("radius_mm") is not None]
        if not t_pts and not s_pts:
            return None
        model = {"placed": [], "t_plane": t_plane, "s_plane": s_plane, "t_pts": t_pts or s_pts, "s_pts": s_pts,
                 "t_breaks": set(t_plane.get("profile_breaks") or []), "s_breaks": set(s_plane.get("profile_breaks") or []),
                 "s_distinct": bool(s_pts) and any(abs(a[1] - b[1]) > 1e-9 for a, b in zip(t_pts, s_pts)),
                 "wl": result.get("wavelength_nm"), "mode": result.get("mode") or "single_pass",
                 "is_cavity": (result.get("mode") or "") in {"standing_wave", "ring"}, "stable": result.get("stable_both_planes")}
    if not model["t_pts"]:
        return None
    tk = theme_tokens(theme)
    pal = PALETTE_DARK if theme == "dark" else PALETTE_LIGHT
    t_col = wavelength_color(model["wl"], theme=theme) if model["wl"] else pal[0]
    s_col = pal[1]
    all_pts = model["t_pts"] + (model["s_pts"] if model["s_distinct"] else [])
    z_lo = min(z for z, _ in all_pts)
    z_hi = max(z for z, _ in all_pts)
    if z_hi <= z_lo:
        z_hi = z_lo + 1.0
    r_lo = min(r for _, r in all_pts)
    r_hi = max(r for _, r in all_pts)
    unit_k, unit = _radius_unit(r_hi)
    span = max(r_hi - r_lo, 1e-12)
    if r_lo > 0.35 * r_hi:  # weakly varying beam: zoom the radius axis so the change is readable
        y_lo = max(0.0, r_lo - 0.18 * span - 0.004 * r_hi)
        y_hi = r_hi + 0.55 * span + 0.004 * r_hi
    else:
        y_lo, y_hi = 0.0, r_hi * 1.22
    ticks = _nice_ticks(y_lo * unit_k, y_hi * unit_k, 7)
    y_lo, y_hi = min(y_lo, ticks[0] / unit_k), max(y_hi, ticks[-1] / unit_k)

    W, H = 1180, 600
    left, right, top, bot = 92, W - 104, 104, H - 96
    pw, ph = right - left, bot - top

    def X(z):
        return left + pw * (z - z_lo) / (z_hi - z_lo)

    def Y(r):
        return bot - ph * (r - y_lo) / (y_hi - y_lo)

    heading = title or "Beam Profile"
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-labelledby="title desc" font-family="{FONT_STACK}" fill="{tk["text"]}">',
        f'<title id="title">{escape(heading)}</title>',
        '<desc id="desc">Beam radius against unfolded axial distance with element-exit callouts.</desc>',
        f'<rect width="{W}" height="{H}" rx="14" fill="{tk["bg"]}"/>',
        f'<rect x="{left}" y="{top}" width="{pw}" height="{ph}" fill="{tk["panel"]}" stroke="{tk["border"]}"/>',
        f'<text x="{left}" y="36" font-size="19" font-weight="700">{escape(heading[:70])} — {escape(_t(lang, "profile"))}</text>',
        f'<text x="{left}" y="58" font-size="12.5" fill="{tk["muted"]}">{escape(_summary_line(model, lang) if model.get("mode") else "")}</text>',
    ]
    # Medium shading + element guide names
    guides = []
    for el, za, zb_ in model["placed"]:
        if zb_ - za > 1e-9 and _is_medium(el) and z_lo <= za and zb_ <= z_hi + 1e-9:
            svg.append(f'<rect x="{X(za):.2f}" y="{top}" width="{max(X(zb_) - X(za), 2.5):.2f}" height="{ph}" fill="{tk["crystal_fill"]}" fill-opacity="0.65"/>')
        if el.get("kind") != "space" or _is_medium(el):
            guides.append((X(0.5 * (za + zb_)), _display_name(el, 16)))
    # Grid + axes
    for tv in ticks:
        y = Y(tv / unit_k)
        if top - 0.5 <= y <= bot + 0.5:
            svg.append(f'<line x1="{left}" y1="{y:.2f}" x2="{right}" y2="{y:.2f}" stroke="{tk["grid"]}"/>')
            svg.append(f'<text x="{left - 10}" y="{y + 4:.2f}" text-anchor="end" font-size="12" fill="{tk["muted"]}">{tv:g}</text>')
            svg.append(f'<text x="{right + 10}" y="{y + 4:.2f}" text-anchor="start" font-size="12" fill="{tk["muted"]}">{2 * tv:g}</text>')
    for zv in _nice_ticks(z_lo, z_hi, 10):
        x = X(zv)
        if left - 0.5 <= x <= right + 0.5:
            svg.append(f'<line x1="{x:.2f}" y1="{top}" x2="{x:.2f}" y2="{bot}" stroke="{tk["grid"]}" stroke-dasharray="2 4"/>')
            svg.append(f'<text x="{x:.2f}" y="{bot + 20}" text-anchor="middle" font-size="12" fill="{tk["muted"]}">{zv:g}</text>')
    svg.append(f'<text x="{(left + right) / 2:.2f}" y="{bot + 46}" text-anchor="middle" font-size="13.5" fill="{tk["muted"]}">{escape(_t(lang, "z_axis"))}</text>')
    svg.append(f'<text x="24" y="{(top + bot) / 2:.2f}" text-anchor="middle" font-size="13.5" fill="{tk["muted"]}" transform="rotate(-90 24 {(top + bot) / 2:.2f})">{escape(_t(lang, "radius"))} ({unit})</text>')
    svg.append(f'<text x="{W - 26}" y="{(top + bot) / 2:.2f}" text-anchor="middle" font-size="13.5" fill="{tk["muted"]}" transform="rotate(90 {W - 26} {(top + bot) / 2:.2f})">{escape(_t(lang, "diameter"))} ({unit})</text>')
    gl = _place_levels([(x, _text_width(n, 10.5) + 8) for x, n in guides], levels=2, gap=4)
    for (x, name), lv in zip(guides, gl):
        svg.append(f'<text x="{x:.2f}" y="{top + 16 + lv * 15}" text-anchor="middle" font-size="10.5" fill="{tk["crystal_stroke"]}">{escape(name)}</text>')

    def curve(pts, color, width, dashed, breaks):
        cmds = []
        for j, (z, r) in enumerate(pts):
            cmds.append(f"{'M' if j == 0 or j in breaks else 'L'} {X(z):.2f} {Y(r):.2f}")
        dash = ' stroke-dasharray="7 4"' if dashed else ""
        svg.append(f'<path d="{" ".join(cmds)}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"{dash}/>')

    svg.append(f'<clipPath id="plotclip"><rect x="{left}" y="{top}" width="{pw}" height="{ph}"/></clipPath><g clip-path="url(#plotclip)">')
    t_area = " ".join(f"{'M' if j == 0 else 'L'} {X(z):.2f} {Y(r):.2f}" for j, (z, r) in enumerate(model["t_pts"]))
    svg.append(f'<path d="{t_area} L {X(model["t_pts"][-1][0]):.2f} {bot} L {X(model["t_pts"][0][0]):.2f} {bot} Z" fill="{t_col}" fill-opacity="0.10"/>')
    curve(model["t_pts"], t_col, 3.0, False, model["t_breaks"])
    if model["s_distinct"]:
        curve(model["s_pts"], s_col, 2.2, True, model["s_breaks"])
    svg.append("</g>")

    # Callouts
    markers = _profile_markers(model, result)
    reqs = []
    for m in markers:
        lines = [f"z = {m['z']:.4g} mm", f"w = {m['r'] * unit_k:.4g} {unit}"]
        if m["kind"] == "waist":
            lines[0] = f"{_t(lang, 'waist')} · z = {m['z']:.4g}"
        reqs.append((X(m["z"]), Y(m["r"]), lines, m["kind"]))
    widths = [max(_text_width(l, 11) for l in lines) + 14 for _, _, lines, _ in reqs]
    lv = _place_levels([(x, w) for (x, _, _, _), w in zip(reqs, widths)], levels=3, gap=4)
    for (x, y, lines, kind), w, level in zip(reqs, widths, lv):
        col = tk["waist"] if kind == "waist" else t_col
        svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{5 if kind != "sample" else 3.8}" fill="{col}" stroke="{tk["panel"]}" stroke-width="1.6"/>')
        above = y - (top + 20) > 60 + level * 44
        by = (y - 22 - level * 44 - 34) if above else (y + 22 + level * 44)
        by = min(max(by, top + 4), bot - 38)
        bx = min(max(x - w / 2, left + 4), right - 4 - w)
        svg.append(f'<line x1="{x:.2f}" y1="{y:.2f}" x2="{x:.2f}" y2="{by + (34 if above else 0):.2f}" stroke="{col}" stroke-width="1" stroke-opacity="0.7"/>')
        svg.append(f'<rect x="{bx:.2f}" y="{by:.2f}" width="{w:.2f}" height="34" rx="5" fill="{tk["panel"]}" fill-opacity="0.95" stroke="{col}" stroke-opacity="0.55"/>')
        svg.append(f'<text x="{bx + w / 2:.2f}" y="{by + 14:.2f}" text-anchor="middle" font-size="10.5" fill="{tk["muted"]}">{escape(lines[0])}</text>')
        svg.append(f'<text x="{bx + w / 2:.2f}" y="{by + 28:.2f}" text-anchor="middle" font-size="11.5" font-weight="700" fill="{col}">{escape(lines[1])}</text>')

    # Legend
    lx, ly = right - 250, 74
    svg.append(f'<line x1="{lx}" y1="{ly}" x2="{lx + 26}" y2="{ly}" stroke="{t_col}" stroke-width="3"/>')
    svg.append(f'<text x="{lx + 32}" y="{ly + 4}" font-size="12">{escape(_t(lang, "tangential") if model["s_distinct"] else _t(lang, "ts_equal"))}</text>')
    if model["s_distinct"]:
        svg.append(f'<line x1="{lx + 130}" y1="{ly}" x2="{lx + 156}" y2="{ly}" stroke="{s_col}" stroke-width="2.4" stroke-dasharray="7 4"/>')
        svg.append(f'<text x="{lx + 162}" y="{ly + 4}" font-size="12">{escape(_t(lang, "sagittal"))}</text>')
    svg.append(f'<path d="M {left} {top} v {ph} h {pw}" stroke="{tk["axis"]}" fill="none" stroke-width="1.2"/>')
    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 3. 1D & 2D Parameter Scan Plots (scan.svg)
# =============================================================================
def render_scan_1d(scan_input: dict, scan_result: dict, *, theme: str = "light", title: str | None = None) -> str | None:
    points = scan_result.get("points") or []
    if len(points) < 2:
        return None
    tk = theme_tokens(theme)
    pal = PALETTE_DARK if theme == "dark" else PALETTE_LIGHT
    mode = scan_result.get("mode") or "single_pass"
    is_cavity = mode != "single_pass"
    xs = [float(p["value"]) for p in points]
    x_min, x_max = min(xs), max(xs)
    if x_max <= x_min:
        x_max = x_min + 1.0

    param = str(scan_result.get("parameter") or "parameter")
    elem = str(scan_result.get("element") or "element")
    heading = title or f"1D Scan: {elem}.{param}"

    W, H = 900, 520 if is_cavity else 400
    left, width = 92, 764

    def x_px(v: float) -> float:
        return left + width * (v - x_min) / (x_max - x_min)

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" font-family="system-ui, sans-serif">',
        f'<title>{escape(heading)}</title>',
        f'<rect width="{W}" height="{H}" rx="12" fill="{tk["bg"]}"/>',
        f'<text x="{left}" y="32" font-size="18" font-weight="700" fill="{tk["text"]}">{escape(heading)}</text>',
        f'<text x="{left}" y="52" font-size="12" fill="{tk["muted"]}">{escape(mode)} · {len(points)} samples'
        + (f' · {scan_result.get("stable_count", 0)} stable (T &amp; S)' if is_cavity else "")
        + '</text>',
    ]

    if is_cavity:
        # Panel A: stability m_T, m_S with |m| < 1 shaded band
        top_a, h_a = 80, 165
        m_vals = []
        for p in points:
            for ax in ("tangential", "sagittal"):
                mv = (p.get(ax) or {}).get("m")
                if isinstance(mv, (int, float)) and math.isfinite(mv):
                    m_vals.append(float(mv))
        m_lo = min(-1.3, max(-4.0, min(m_vals) if m_vals else -1.5))
        m_hi = max(1.3, min(4.0, max(m_vals) if m_vals else 1.5))

        def ya(v: float) -> float:
            clamped = max(m_lo, min(m_hi, v))
            return top_a + h_a * (1.0 - (clamped - m_lo) / (m_hi - m_lo))

        y_p1, y_m1 = ya(1.0), ya(-1.0)
        svg.append(f'<rect x="{left}" y="{y_p1:.2f}" width="{width}" height="{y_m1 - y_p1:.2f}" fill="{tk["stable_fill"]}" fill-opacity="0.55"/>')
        svg.append(f'<line x1="{left}" y1="{y_p1:.2f}" x2="{left + width}" y2="{y_p1:.2f}" stroke="{tk["stable_stroke"]}" stroke-width="1" stroke-dasharray="4 3"/>')
        svg.append(f'<line x1="{left}" y1="{y_m1:.2f}" x2="{left + width}" y2="{y_m1:.2f}" stroke="{tk["stable_stroke"]}" stroke-width="1" stroke-dasharray="4 3"/>')
        for i in range(5):
            yv = m_lo + (m_hi - m_lo) * i / 4.0
            yp = ya(yv)
            svg.append(f'<line x1="{left}" y1="{yp:.2f}" x2="{left + width}" y2="{yp:.2f}" stroke="{tk["grid"]}"/>')
            svg.append(f'<text x="{left - 10}" y="{yp + 4:.2f}" text-anchor="end" font-size="11" fill="{tk["muted"]}">{yv:.3g}</text>')
        svg.append(f'<path d="M {left} {top_a} v {h_a} h {width}" fill="none" stroke="{tk["axis"]}"/>')
        svg.append(f'<text x="{left}" y="{top_a - 8}" font-size="12" font-weight="600" fill="{tk["text"]}">Stability m = (A+D)/2  (|m| &lt; 1 shaded)</text>')
        for ax, col, dash in (("tangential", pal[0], ""), ("sagittal", pal[1], ' stroke-dasharray="6 4"')):
            cmds = []
            open_seg = False
            for p in points:
                mv = (p.get(ax) or {}).get("m")
                if isinstance(mv, (int, float)) and math.isfinite(mv) and abs(mv) <= 10.0:
                    cmds.append(f"{'L' if open_seg else 'M'} {x_px(float(p['value'])):.2f} {ya(float(mv)):.2f}")
                    open_seg = True
                else:
                    open_seg = False
            if cmds:
                svg.append(f'<path d="{" ".join(cmds)}" fill="none" stroke="{col}" stroke-width="2.2"{dash}/>')

    # Panel B (or sole panel for single-pass): Output radius w_T, w_S
    top_b = 290 if is_cavity else 86
    h_b = 165 if is_cavity else 245
    r_vals = []
    for p in points:
        for ax in ("tangential", "sagittal"):
            rv = ((p.get(ax) or {}).get("output") or {}).get("radius_mm")
            if isinstance(rv, (int, float)) and math.isfinite(rv):
                r_vals.append(float(rv))
    r_hi = max(r_vals) * 1.08 if r_vals else 1.0
    if r_hi <= 0:
        r_hi = 1.0

    def yb(v: float) -> float:
        return top_b + h_b * (1.0 - max(0.0, min(r_hi, v)) / r_hi)

    for i in range(5):
        yv = r_hi * i / 4.0
        yp = yb(yv)
        svg.append(f'<line x1="{left}" y1="{yp:.2f}" x2="{left + width}" y2="{yp:.2f}" stroke="{tk["grid"]}"/>')
        svg.append(f'<text x="{left - 10}" y="{yp + 4:.2f}" text-anchor="end" font-size="11" fill="{tk["muted"]}">{yv:.3g}</text>')
    for i in range(6):
        xv = x_min + (x_max - x_min) * i / 5.0
        xp = x_px(xv)
        svg.append(f'<text x="{xp:.2f}" y="{top_b + h_b + 18:.2f}" text-anchor="middle" font-size="11" fill="{tk["muted"]}">{xv:.4g}</text>')
    svg.append(f'<path d="M {left} {top_b} v {h_b} h {width}" fill="none" stroke="{tk["axis"]}"/>')
    svg.append(f'<text x="{left}" y="{top_b - 8}" font-size="12" font-weight="600" fill="{tk["text"]}">Output Beam Radius w (mm)</text>')

    for ax, col, dash in (("tangential", pal[0], ""), ("sagittal", pal[1], ' stroke-dasharray="6 4"')):
        cmds = []
        open_seg = False
        for p in points:
            rv = ((p.get(ax) or {}).get("output") or {}).get("radius_mm")
            if isinstance(rv, (int, float)) and math.isfinite(rv):
                cmds.append(f"{'L' if open_seg else 'M'} {x_px(float(p['value'])):.2f} {yb(float(rv)):.2f}")
                open_seg = True
            else:
                open_seg = False
        if cmds:
            svg.append(f'<path d="{" ".join(cmds)}" fill="none" stroke="{col}" stroke-width="2.3"{dash}/>')

    # Legend
    lx = left + width - 220
    svg.append(f'<line x1="{lx}" y1="32" x2="{lx + 24}" y2="32" stroke="{pal[0]}" stroke-width="2.6"/>')
    svg.append(f'<text x="{lx + 30}" y="36" font-size="12" fill="{tk["text"]}">Tangential T</text>')
    svg.append(f'<line x1="{lx + 118}" y1="32" x2="{lx + 142}" y2="32" stroke="{pal[1]}" stroke-width="2.4" stroke-dasharray="6 4"/>')
    svg.append(f'<text x="{lx + 148}" y="36" font-size="12" fill="{tk["text"]}">Sagittal S</text>')
    svg.append(f'<text x="{left + width / 2:.2f}" y="{H - 14}" text-anchor="middle" font-size="13" fill="{tk["muted"]}">{escape(elem)} · {escape(param)}</text>')
    svg.append("</svg>")
    return "\n".join(svg)


def render_scan_2d(scan_input: dict, scan_result: dict, *, theme: str = "light", title: str | None = None) -> str | None:
    xs = scan_result.get("x") or []
    ys = scan_result.get("y") or []
    maps = scan_result.get("maps") or {}
    both = maps.get("stable_both") or []
    mt = maps.get("tangential") or []
    ms = maps.get("sagittal") or []
    if not xs or not ys or not both:
        return None
    tk = theme_tokens(theme)
    nx, ny = len(xs), len(ys)
    x_axis = scan_result.get("x_axis") or {}
    y_axis = scan_result.get("y_axis") or {}
    elems = ((scan_input or {}).get("system") or {}).get("elements") or []
    x_el = elems[x_axis["element_index"]].get("name") if x_axis.get("element_index") is not None and x_axis["element_index"] < len(elems) else "X"
    y_el = elems[y_axis["element_index"]].get("name") if y_axis.get("element_index") is not None and y_axis["element_index"] < len(elems) else "Y"
    x_lbl = f"{x_el} · {x_axis.get('parameter', '')}"
    y_lbl = f"{y_el} · {y_axis.get('parameter', '')}"
    heading = title or f"2D Stability Map: {x_lbl} vs {y_lbl}"

    W, H = 820, 560
    left, top, size_w, size_h = 104, 84, 520, 390
    cw, ch = size_w / nx, size_h / ny

    stable_n = 0
    total_n = nx * ny
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" font-family="system-ui, sans-serif">',
        f'<title>{escape(heading)}</title>',
        f'<rect width="{W}" height="{H}" rx="12" fill="{tk["bg"]}"/>',
        f'<text x="{left}" y="34" font-size="17" font-weight="700" fill="{tk["text"]}">{escape(heading[:58])}</text>',
    ]

    cells = []
    for yi in range(ny):
        for xi in range(nx):
            b = both[yi][xi]
            if b is None:
                col = tk["invalid_fill"]
            elif b == 1:
                col = tk["stable_stroke"]
                stable_n += 1
            else:
                t_ok = mt and mt[yi][xi] is not None and abs(mt[yi][xi]) < 1.0
                s_ok = ms and ms[yi][xi] is not None and abs(ms[yi][xi]) < 1.0
                col = tk["single_fill"] if (t_ok or s_ok) else tk["unstable_fill"]
            px = left + xi * cw
            py = top + (ny - 1 - yi) * ch
            cells.append(f'<rect x="{px:.2f}" y="{py:.2f}" width="{cw + 0.4:.2f}" height="{ch + 0.4:.2f}" fill="{col}"/>')

    svg.append(f'<text x="{left}" y="54" font-size="12" fill="{tk["muted"]}">{nx}×{ny} grid · {stable_n}/{total_n} ({100.0 * stable_n / max(total_n, 1):.1f}%) stable in both T &amp; S</text>')
    svg.extend(cells)
    svg.append(f'<rect x="{left}" y="{top}" width="{size_w}" height="{size_h}" fill="none" stroke="{tk["axis"]}" stroke-width="1.4"/>')

    # Ticks
    for i in range(5):
        frac = i / 4.0
        xi = min(nx - 1, round(frac * (nx - 1)))
        yi = min(ny - 1, round(frac * (ny - 1)))
        tx = left + (xi + 0.5) * cw
        ty = top + (ny - 1 - yi + 0.5) * ch
        svg.append(f'<text x="{tx:.2f}" y="{top + size_h + 20}" text-anchor="middle" font-size="11" fill="{tk["muted"]}">{xs[xi]:.4g}</text>')
        svg.append(f'<text x="{left - 10}" y="{ty + 4:.2f}" text-anchor="end" font-size="11" fill="{tk["muted"]}">{ys[yi]:.4g}</text>')

    svg.append(f'<text x="{left + size_w / 2:.2f}" y="{H - 22}" text-anchor="middle" font-size="13" fill="{tk["text"]}">{escape(x_lbl)}</text>')
    svg.append(f'<text x="26" y="{top + size_h / 2:.2f}" text-anchor="middle" font-size="13" fill="{tk["text"]}" transform="rotate(-90 26 {top + size_h / 2:.2f})">{escape(y_lbl)}</text>')

    # Legend panel on right
    lx = left + size_w + 26
    svg.append(f'<rect x="{lx}" y="{top}" width="148" height="148" rx="8" fill="{tk["panel"]}" stroke="{tk["border"]}"/>')
    for idx, (col, label) in enumerate((
        (tk["stable_stroke"], "Stable (T & S)"),
        (tk["single_fill"], "Stable (1 plane)"),
        (tk["unstable_fill"], "Unstable"),
        (tk["invalid_fill"], "Invalid / OOB"),
    )):
        ly = top + 24 + idx * 30
        svg.append(f'<rect x="{lx + 14}" y="{ly - 10}" width="16" height="16" rx="3" fill="{col}" stroke="{tk["border"]}"/>')
        svg.append(f'<text x="{lx + 38}" y="{ly + 2}" font-size="11.5" fill="{tk["text"]}">{escape(label)}</text>')
    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 4. 1D Study Charts (chart.svg)
# =============================================================================
def _extract_series(output, x_key, y_key):
    xs = _nested(output, x_key)
    ys = _nested(output, y_key)
    if isinstance(xs, list) and isinstance(ys, list) and len(xs) == len(ys) and xs:
        pts = [(float(x), float(y)) for x, y in zip(xs, ys)
               if isinstance(x, (int, float)) and isinstance(y, (int, float))
               and math.isfinite(x) and math.isfinite(y)]
        if pts:
            return pts
    rows = output.get("rows")
    if isinstance(rows, list) and rows:
        pts = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            x, y = _nested(row, x_key), _nested(row, y_key)
            if isinstance(x, (int, float)) and isinstance(y, (int, float)) and math.isfinite(x) and math.isfinite(y):
                pts.append((float(x), float(y)))
        if pts:
            return pts
    return []


def render_study_chart(title: str, study, output: dict, *, theme: str = "light") -> str | None:
    """Render a study's declared 1D chart spec into a clean standalone SVG, or None."""
    chart = getattr(study, "chart", None)
    plots = getattr(study, "plots", None) or {}
    if plots:
        panels = [_chart_svg(f"{title} · {label}", spec, output, theme)
                  for label, spec in plots.items()]
        if chart:
            panels.insert(0, _chart_svg(title, chart, output, theme))
        panels = [panel for panel in panels if panel]
        if not panels:
            return None
        children = []
        for i, panel in enumerate(panels):
            panel = panel.replace('id="title"', f'id="title-{i}"').replace('id="desc"', f'id="desc-{i}"')
            panel = panel.replace('aria-labelledby="title desc"', f'aria-labelledby="title-{i} desc-{i}"')
            children.append(panel.replace("<svg ", f'<svg y="{i * 400}" width="848" height="400" ', 1))
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 848 {len(panels) * 400}">' + "".join(children) + "</svg>"
    return _chart_svg(title, chart, output, theme)


def _chart_svg(title, chart, output, theme):
    if not chart or not isinstance(chart, (tuple, list)) or len(chart) < 3:
        return None
    tk = theme_tokens(theme)
    pal = PALETTE_DARK if theme == "dark" else PALETTE_LIGHT
    x_label, y_label, specs = chart[0], chart[1], chart[2]
    categories = []
    series = []
    for index, item in enumerate(specs):
        if len(item) < 3:
            continue
        label, x_key, y_key = item[0], item[1], item[2]
        mode = item[3] if len(item) > 3 else "lines"
        if mode in ("bar", "bars"):
            names, values = _nested(output, x_key), _nested(output, y_key)
            pts = []
            for name, value in zip(names or [], values or []):
                if isinstance(value, (int, float)) and math.isfinite(value):
                    if name not in categories:
                        categories.append(name)
                    pts.append((categories.index(name), float(value)))
        else:
            pts = _extract_series(output, x_key, y_key)
        if pts:
            series.append((str(label), pal[index % len(pal)], str(mode), pts))
    if not series:
        return None

    all_x = [p[0] for _, _, _, pts in series for p in pts]
    all_y = [p[1] for _, _, _, pts in series for p in pts]
    x_min, x_max = min(all_x), max(all_x)
    y_min, y_max = min(all_y), max(all_y)
    if categories:
        x_min, x_max = -.5, len(categories)-.5
        y_min, y_max = min(y_min, 0.), max(y_max, 0.)
    if x_max <= x_min:
        x_max = x_min + 1.0
    if y_max <= y_min:
        pad = abs(y_min) * 0.1 if y_min else 1.0
        y_min -= pad
        y_max += pad

    left, top, width, height = 96, 92, 704, 232

    def xy(x, y):
        px = left + width * (x - x_min) / (x_max - x_min)
        py = top + height * (1 - (y - y_min) / (y_max - y_min))
        return px, py

    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 848 400" role="img" '
        f'aria-labelledby="title desc" font-family="system-ui, sans-serif" fill="{tk["text"]}">',
        f'<title id="title">{escape(title)}</title>',
        f'<desc id="desc">{escape(str(y_label))} vs {escape(str(x_label))}</desc>',
        f'<rect width="848" height="400" rx="12" fill="{tk["bg"]}"/>',
        f'<text x="{left}" y="33" font-size="18" font-weight="650">{escape(title)}</text>',
        f'<text x="{left}" y="67" font-size="13" fill="{tk["muted"]}">{escape(str(y_label))}</text>',
    ]
    for i in range(5):
        frac = i / 4
        gx = left + width * frac
        gy = top + height * (1 - frac)
        xv = x_min + (x_max - x_min) * frac
        yv = y_min + (y_max - y_min) * frac
        svg.extend([
            f'<path d="M {left} {gy:.2f} h {width}" stroke="{tk["grid"]}"/>',
            f'<text x="{left - 10}" y="{gy + 4:.2f}" text-anchor="end" font-size="12" fill="{tk["muted"]}">{yv:.4g}</text>',
        ])
        if not categories:
            svg.append(f'<text x="{gx:.2f}" y="347" text-anchor="middle" font-size="12" fill="{tk["muted"]}">{xv:.4g}</text>')
    for index, name in enumerate(categories):
        gx, _ = xy(index, 0)
        if index % max(1, math.ceil(len(categories)/10)) == 0:
            svg.append(f'<text x="{gx:.2f}" y="347" text-anchor="middle" font-size="10">{escape(str(name))}</text>')
    svg.append(f'<path d="M {left} {top} v {height} h {width}" stroke="{tk["axis"]}" fill="none"/>')

    for i, (label, color, mode, pts) in enumerate(series):
        if mode in ("bar", "bars"):
            bar_width = .72 * width / max(1, len(categories)) / len(series)
            baseline = xy(0, 0)[1]
            for x, y in pts:
                px, py = xy(x, y)
                xpos = px + (i - len(series) / 2) * bar_width
                svg.append(f'<rect x="{xpos:.2f}" y="{min(baseline, py):.2f}" width="{bar_width:.2f}" height="{abs(baseline-py):.2f}" fill="{color}"><title>{escape(str(categories[x]))}: {y:.6g}</title></rect>')
        elif len(pts) == 1 or "markers" in mode and "lines" not in mode:
            for x, y in pts:
                px, py = xy(x, y)
                svg.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3.5" fill="{color}"/>')
        else:
            path = " ".join(f"{'M' if j == 0 else 'L'} {xy(x, y)[0]:.2f} {xy(x, y)[1]:.2f}" for j, (x, y) in enumerate(pts))
            svg.append(f'<path d="{path}" stroke="{color}" stroke-width="2.2" fill="none"/>')
        lx = left + 260 + (i % 3) * 180
        ly = 56 + (i // 3) * 18
        svg.append(f'<path d="M {lx} {ly} h 18" stroke="{color}" stroke-width="3"/>'
                   f'<text x="{lx + 24}" y="{ly + 4}" font-size="11">{escape(label[:22])}</text>')

    svg.extend([f'<text x="448" y="379" text-anchor="middle" font-size="13" fill="{tk["muted"]}">{escape(str(x_label))}</text>', '</svg>'])
    return "\n".join(svg)


# =============================================================================
# 5. 2D Transverse Intensity / Beam Spot Heatmap (PNG + Hybrid Vector SVG)
# =============================================================================
def _inferno_rgb(norm: np.ndarray) -> np.ndarray:
    """Map normalized [0, 1] 2D array to uint8 RGB using Inferno-like perceptually uniform stops."""
    flat = np.clip(norm, 0.0, 1.0)
    xs = np.array([s[0] for s in INFERNO_STOPS], dtype=np.float64)
    rgb = np.zeros((*flat.shape, 3), dtype=np.uint8)
    for ch in range(3):
        ys = np.array([s[1][ch] for s in INFERNO_STOPS], dtype=np.float64)
        rgb[..., ch] = np.clip(np.round(np.interp(flat, xs, ys)), 0, 255).astype(np.uint8)
    return rgb


def extract_raster_2d(data: dict, study=None) -> dict | None:
    """Normalize either receiver_intensity output or any RasterView study output into a common 2D dict."""
    if not isinstance(data, dict):
        return None
    # Case A: receiver_intensity / SampledField.measurement(include_intensity=True)
    if isinstance(data.get("intensity"), dict) and "density_w_per_mm2" in data["intensity"]:
        grid = np.asarray(data["intensity"]["density_w_per_mm2"], dtype=np.float64)
        edges = np.asarray(data["intensity"]["edges_mm"], dtype=np.float64)
        if grid.ndim == 2 and grid.size >= 4:
            return {
                "z": grid,
                "x_min": float(edges[0]), "x_max": float(edges[-1]),
                "y_min": float(edges[0]), "y_max": float(edges[-1]),
                "x_label": "Tangential x (mm)", "y_label": "Sagittal y (mm)",
                "z_label": "Irradiance (W/mm²)",
                "radii_mm": data.get("radii_mm"),
                "centers_mm": data.get("centers_mm"),
                "power_w": data.get("power_w"),
                "wavelength_nm": data.get("wavelength_nm"),
                "y_down": False,
            }
    # Case B: Study with RasterView metadata
    raster = getattr(study, "raster", None) if study is not None else None
    if raster is not None:
        z_raw = _nested(data, raster.z)
        x_raw = _nested(data, raster.x)
        y_raw = _nested(data, raster.y)
        if isinstance(z_raw, list) and z_raw and isinstance(z_raw[0], list):
            grid = np.asarray(z_raw, dtype=np.float64)
            if grid.ndim == 2 and grid.size >= 4:
                xv = np.asarray(x_raw, dtype=np.float64) if isinstance(x_raw, list) and x_raw else np.arange(grid.shape[1])
                yv = np.asarray(y_raw, dtype=np.float64) if isinstance(y_raw, list) and y_raw else np.arange(grid.shape[0])
                z_lbl = _nested(data, raster.value_label_path) if raster.value_label_path else raster.label
                return {
                    "z": grid,
                    "x_min": float(xv[0]), "x_max": float(xv[-1]),
                    "y_min": float(yv[0]), "y_max": float(yv[-1]),
                    "x_label": str(raster.x_label), "y_label": str(raster.y_label),
                    "z_label": str(z_lbl or "Intensity"),
                    "radii_mm": data.get("radii_mm"),
                    "centers_mm": data.get("centers_mm"),
                    "power_w": data.get("power_w"),
                    "wavelength_nm": data.get("wavelength_nm"),
                    "y_down": bool(raster.y_down),
                }
    return None


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    c = str(color or "#0f172a").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return (15, 23, 42)
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))


def _render_intensity_png_matplotlib(
    raw: np.ndarray,
    spec: dict,
    *,
    z_min: float,
    z_max: float,
    heading: str,
    meta_parts: list[str],
    tk: dict,
) -> bytes | None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Ellipse
        plt.rcParams["font.sans-serif"] = [
            "Microsoft YaHei", "SimHei", "Noto Sans CJK SC",
            "PingFang SC", "Arial Unicode MS", "DejaVu Sans",
        ]
        plt.rcParams["axes.unicode_minus"] = False
    except Exception:
        return None

    masked = np.ma.masked_invalid(raw)
    base_cmap = plt.get_cmap("inferno")
    cmap = base_cmap.with_extremes(bad=tk["bg"]) if hasattr(base_cmap, "with_extremes") else base_cmap.copy()
    if not hasattr(base_cmap, "with_extremes"):
        cmap.set_bad(color=tk["bg"])

    fig, ax = plt.subplots(figsize=(6.8, 5.7), dpi=160)
    fig.patch.set_facecolor(tk["bg"])
    ax.set_facecolor(tk["bg"])

    y_down = bool(spec.get("y_down"))
    extent = (
        [spec["x_min"], spec["x_max"], spec["y_max"], spec["y_min"]]
        if y_down else
        [spec["x_min"], spec["x_max"], spec["y_min"], spec["y_max"]]
    )
    interp = "nearest" if raw.shape[0] <= 32 else "bilinear"
    im = ax.imshow(
        masked,
        cmap=cmap,
        vmin=z_min,
        vmax=z_max if z_max > z_min else z_min + 1.0,
        origin="upper" if y_down else "lower",
        extent=extent,
        aspect="equal",
        interpolation=interp,
    )

    radii = spec.get("radii_mm") or {}
    centers = spec.get("centers_mm") or {}
    if isinstance(radii, dict) and radii.get("tangential") and radii.get("sagittal"):
        cx_mm = float(centers.get("tangential") or 0.0)
        cy_mm = float(centers.get("sagittal") or 0.0)
        rx_mm = float(radii["tangential"])
        ry_mm = float(radii["sagittal"])
        ax.add_patch(Ellipse(
            (cx_mm, cy_mm), width=2.0 * rx_mm, height=2.0 * ry_mm,
            facecolor="none", edgecolor="#38bdf8", linewidth=1.6, linestyle="--",
        ))
        ax.plot([cx_mm], [cy_mm], marker="+", markersize=9, color="#38bdf8", markeredgewidth=1.4)

    ax.set_xlabel(spec["x_label"], color=tk["text"], fontsize=10.5)
    ax.set_ylabel(spec["y_label"], color=tk["text"], fontsize=10.5)
    ax.tick_params(colors=tk["muted"], labelsize=9.2)
    for sp in ax.spines.values():
        sp.set_color(tk["axis"])

    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label(spec["z_label"], color=tk["text"], fontsize=10.0)
    cbar.ax.yaxis.set_tick_params(color=tk["muted"], labelsize=9.0)
    plt.setp(cbar.ax.get_yticklabels(), color=tk["muted"])
    cbar.outline.set_edgecolor(tk["axis"])

    fig.suptitle(heading[:64], color=tk["text"], fontsize=13.0, fontweight="bold", y=0.975)
    if meta_parts:
        ax.set_title(" · ".join(meta_parts), color=tk["muted"], fontsize=9.6, pad=10)

    fig.tight_layout(rect=(0.0, 0.0, 1.0, 0.935))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=tk["bg"], dpi=160)
    plt.close(fig)
    return buf.getvalue()


def render_intensity_2d(data: dict, *, study=None, title: str | None = None, theme: str = "dark") -> tuple[str, bytes] | None:
    """Render a 2D transverse intensity/temperature map as BOTH a vector-annotated SVG and a publication PNG."""
    spec = extract_raster_2d(data, study)
    if spec is None:
        return None
    raw = np.asarray(spec["z"], dtype=np.float64)
    valid = np.isfinite(raw)
    if not np.any(valid):
        return None
    z_min = float(raw[valid].min())
    z_max = float(raw[valid].max())
    denom = z_max - z_min if z_max > z_min else 1.0
    norm = np.where(valid, (raw - z_min) / denom, 0.0)
    # Orient y_up unless y_down is explicitly requested
    display = norm if spec["y_down"] else norm[::-1, :]
    valid_disp = valid if spec["y_down"] else valid[::-1, :]
    tk = theme_tokens(theme)
    rgb = _inferno_rgb(display)
    rgb[~valid_disp] = _hex_to_rgb(tk["bg"])

    # Upscale cleanly for crisp embedded heatmap (and Pillow fallback)
    resample_mode = Image.Resampling.NEAREST if raw.shape[0] <= 32 else Image.Resampling.BILINEAR
    raw_im = Image.fromarray(rgb, mode="RGB").resize((420, 420), resample=resample_mode)
    raw_buf = io.BytesIO()
    raw_im.save(raw_buf, format="PNG")
    heatmap_b64 = base64.b64encode(raw_buf.getvalue()).decode("ascii")

    radii = spec.get("radii_mm") or {}
    centers = spec.get("centers_mm") or {}
    heading = title or "2D Transverse Beam Intensity"
    meta_parts = []
    if spec.get("wavelength_nm"):
        meta_parts.append(f"λ = {float(spec['wavelength_nm']):g} nm")
    if spec.get("power_w") is not None:
        meta_parts.append(f"P = {float(spec['power_w']):.4g} W")
    if isinstance(radii, dict) and radii.get("tangential"):
        meta_parts.append(f"w_T = {float(radii['tangential']):.4g} mm, w_S = {float(radii.get('sagittal') or radii['tangential']):.4g} mm")
    if z_min > 0 and z_max > z_min:
        meta_parts.append(f"Range = {z_min:.4g} – {z_max:.4g}")
    else:
        meta_parts.append(f"Peak = {z_max:.4g}")

    # Publication standalone PNG via matplotlib (proper title, axes, ticks, colorbar & NaN masking)
    png_bytes = _render_intensity_png_matplotlib(
        raw, spec, z_min=z_min, z_max=z_max, heading=heading, meta_parts=meta_parts, tk=tk,
    )
    if png_bytes is None:
        # Fallback to Pillow only when matplotlib is unavailable
        png_w, png_h = 540, 480
        canvas = Image.new("RGB", (png_w, png_h), tk["bg"])
        canvas.paste(raw_im, (40, 32))
        bar_h = 420
        bar_arr = np.linspace(1.0, 0.0, bar_h)[:, None]
        bar_rgb = _inferno_rgb(np.repeat(bar_arr, 20, axis=1))
        canvas.paste(Image.fromarray(bar_rgb, mode="RGB"), (480, 32))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle([39, 31, 460, 452], outline=tk["axis"], width=1)
        draw.rectangle([479, 31, 500, 452], outline=tk["axis"], width=1)
        if isinstance(radii, dict) and radii.get("tangential") and radii.get("sagittal"):
            cx_mm = float(centers.get("tangential") or 0.0)
            cy_mm = float(centers.get("sagittal") or 0.0)
            rx_mm = float(radii["tangential"])
            ry_mm = float(radii["sagittal"])
            dx_span = spec["x_max"] - spec["x_min"] or 1.0
            dy_span = spec["y_max"] - spec["y_min"] or 1.0
            px = 40 + 420 * (cx_mm - spec["x_min"]) / dx_span
            py = 32 + 420 * ((cy_mm - spec["y_min"]) / dy_span if spec["y_down"] else (1.0 - (cy_mm - spec["y_min"]) / dy_span))
            prx = 420 * rx_mm / abs(dx_span)
            pry = 420 * ry_mm / abs(dy_span)
            draw.ellipse([px - prx, py - pry, px + prx, py + pry], outline="#38bdf8", width=2)
        png_out = io.BytesIO()
        canvas.save(png_out, format="PNG")
        png_bytes = png_out.getvalue()

    # Build publication SVG wrapping the crisp heatmap + vector axes, ticks, colorbar & annotations
    W, H = 680, 560
    left, top, box = 92, 76, 420

    # Colorbar gradient stops
    stops_svg = "\n".join(
        f'<stop offset="{(1.0 - pos) * 100:.1f}%" stop-color="rgb({c[0]},{c[1]},{c[2]})"/>'
        for pos, c in reversed(INFERNO_STOPS)
    )
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" font-family="system-ui, sans-serif">',
        f'<title>{escape(heading)}</title>',
        f'<defs><linearGradient id="cbar" x1="0" y1="0" x2="0" y2="1">{stops_svg}</linearGradient></defs>',
        f'<rect width="{W}" height="{H}" rx="12" fill="{tk["bg"]}"/>',
        f'<text x="{left}" y="32" font-size="17" font-weight="700" fill="{tk["text"]}">{escape(heading[:52])}</text>',
        f'<text x="{left}" y="52" font-size="11.5" fill="{tk["muted"]}">{escape(" · ".join(meta_parts))}</text>',
        f'<image x="{left}" y="{top}" width="{box}" height="{box}" href="data:image/png;base64,{heatmap_b64}" preserveAspectRatio="none"/>',
        f'<rect x="{left}" y="{top}" width="{box}" height="{box}" fill="none" stroke="{tk["axis"]}" stroke-width="1.4"/>',
    ]

    # 2-sigma ellipse + crosshair
    if isinstance(radii, dict) and radii.get("tangential") and radii.get("sagittal"):
        cx_mm = float(centers.get("tangential") or 0.0)
        cy_mm = float(centers.get("sagittal") or 0.0)
        rx_mm = float(radii["tangential"])
        ry_mm = float(radii["sagittal"])
        dx_span = spec["x_max"] - spec["x_min"] or 1.0
        dy_span = spec["y_max"] - spec["y_min"] or 1.0
        px = left + box * (cx_mm - spec["x_min"]) / dx_span
        py = top + box * ((cy_mm - spec["y_min"]) / dy_span if spec["y_down"] else (1.0 - (cy_mm - spec["y_min"]) / dy_span))
        prx = box * rx_mm / abs(dx_span)
        pry = box * ry_mm / abs(dy_span)
        svg.append(f'<ellipse cx="{px:.2f}" cy="{py:.2f}" rx="{prx:.2f}" ry="{pry:.2f}" fill="none" stroke="#38bdf8" stroke-width="1.8" stroke-dasharray="6 4"/>')
        svg.append(f'<line x1="{px - 8:.2f}" y1="{py:.2f}" x2="{px + 8:.2f}" y2="{py:.2f}" stroke="#38bdf8" stroke-width="1.4"/>')
        svg.append(f'<line x1="{px:.2f}" y1="{py - 8:.2f}" x2="{px:.2f}" y2="{py + 8:.2f}" stroke="#38bdf8" stroke-width="1.4"/>')

    # Axes ticks
    for i in range(5):
        frac = i / 4.0
        tx = left + box * frac
        ty = top + box * (1.0 - frac)
        xv = spec["x_min"] + (spec["x_max"] - spec["x_min"]) * frac
        yv = spec["y_max"] - (spec["y_max"] - spec["y_min"]) * frac if spec["y_down"] else spec["y_min"] + (spec["y_max"] - spec["y_min"]) * frac
        svg.append(f'<text x="{tx:.2f}" y="{top + box + 20}" text-anchor="middle" font-size="11" fill="{tk["muted"]}">{xv:.3g}</text>')
        svg.append(f'<text x="{left - 10}" y="{ty + 4:.2f}" text-anchor="end" font-size="11" fill="{tk["muted"]}">{yv:.3g}</text>')

    # Colorbar
    cb_x = left + box + 24
    svg.append(f'<rect x="{cb_x}" y="{top}" width="20" height="{box}" fill="url(#cbar)" stroke="{tk["axis"]}"/>')
    for i in range(5):
        frac = i / 4.0
        cy_tick = top + box * (1.0 - frac)
        zv = z_min + (z_max - z_min) * frac
        svg.append(f'<text x="{cb_x + 28}" y="{cy_tick + 4:.2f}" font-size="10.5" fill="{tk["muted"]}">{zv:.3g}</text>')
    svg.append(f'<text x="{cb_x + 10}" y="{top - 10}" text-anchor="middle" font-size="10.5" fill="{tk["muted"]}">{escape(spec["z_label"][:22])}</text>')

    svg.append(f'<text x="{left + box / 2:.2f}" y="{H - 18}" text-anchor="middle" font-size="12.5" fill="{tk["text"]}">{escape(spec["x_label"])}</text>')
    svg.append(f'<text x="24" y="{top + box / 2:.2f}" text-anchor="middle" font-size="12.5" fill="{tk["text"]}" transform="rotate(-90 24 {top + box / 2:.2f})">{escape(spec["y_label"])}</text>')
    svg.append("</svg>")
    return "\n".join(svg), png_bytes


# =============================================================================
# 6. Full-Chain Overview & Multi-Wavelength Beam Profile (chain_*.svg)
# =============================================================================
def _chain_layout_offsets(graph: dict) -> tuple[list[dict], dict[str, float], float]:
    layouts = [n for n in (graph.get("nodes") or []) if n.get("kind") == "layout"]
    offsets = {}
    cursor = 0.0
    gap = 25.0
    for node in layouts:
        offsets[node["uid"]] = cursor
        elems = ((node.get("project") or {}).get("system") or {}).get("elements") or []
        span = sum(float(e.get("length_mm") or 0.0) for e in elems)
        cursor += max(span, 20.0) + gap
    total = max(cursor - gap, 1.0) if layouts else 1.0
    return layouts, offsets, total


def render_chain_layout(graph: dict, chain_run: dict, *, theme: str = "light", title: str | None = None) -> str | None:
    """Render an unfolded multi-section SystemChain optical schematic with wavelength-colored envelopes."""
    layouts, offsets, total_z = _chain_layout_offsets(graph)
    if not layouts:
        return None
    tk = theme_tokens(theme)
    spatial = chain_run.get("spatial") or {}
    segments = spatial.get("segments") or []

    # Collect spatial beam traces in global chain z coordinates
    traces = []
    max_r = 0.5
    for seg in segments:
        off = offsets.get(seg.get("node_uid"), 0.0)
        wl = seg.get("wavelength_nm")
        basis = seg.get("basis") or "propagated"
        pts_t, pts_s = [], []
        for s in seg.get("samples") or []:
            z = off + float(s.get("z_mm") or 0.0)
            rad = s.get("radii_mm")
            if isinstance(rad, dict) and rad.get("tangential") is not None:
                rt = float(rad["tangential"])
                rs = float(rad.get("sagittal") or rt)
            elif s.get("radius_mm") is not None:
                rt = rs = float(s["radius_mm"])
            else:
                continue
            if math.isfinite(rt) and math.isfinite(rs):
                pts_t.append((z, rt))
                pts_s.append((z, rs))
                max_r = max(max_r, rt, rs)
        if len(pts_t) >= 2:
            traces.append({
                "label": f"{seg.get('channel_uid') or seg.get('path_uid') or 'beam'} ({wl:g} nm)" if wl else str(seg.get("channel_uid") or "beam"),
                "wavelength_nm": wl,
                "basis": basis,
                "pts_t": pts_t,
                "pts_s": pts_s,
            })

    W, H = 1040, 450
    left, right, top, bot = 56, 1004, 110, 344
    plot_w = right - left
    cy = 0.5 * (top + bot)
    half_h = 0.5 * (bot - top)
    beam_scale = half_h * 0.68 / max_r

    def xz(z: float) -> float:
        return left + plot_w * z / total_z

    heading = title or graph.get("title") or "BeamWeft System Chain"
    node_status = {n.get("uid"): n for n in (chain_run.get("nodes") or [])}

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" font-family="system-ui, sans-serif">',
        f'<title>{escape(heading)}</title>',
        f'<rect width="{W}" height="{H}" rx="12" fill="{tk["bg"]}"/>',
        f'<text x="28" y="34" font-size="18" font-weight="700" fill="{tk["text"]}">{escape(heading[:62])}</text>',
        f'<text x="28" y="54" font-size="12" fill="{tk["muted"]}">Status: {escape(str(chain_run.get("status", "—")))} · {len(layouts)} optical sections · {len(traces)} spatial beam traces</text>',
    ]

    # Section boxes
    for node in layouts:
        uid = node["uid"]
        off = offsets[uid]
        elems = ((node.get("project") or {}).get("system") or {}).get("elements") or []
        span = max(sum(float(e.get("length_mm") or 0.0) for e in elems), 20.0)
        x0, x1 = xz(off), xz(off + span)
        box_w = x1 - x0 + 16.0
        st = (node_status.get(uid) or {}).get("model_status") or (node_status.get(uid) or {}).get("status") or ""
        svg.append(f'<rect x="{x0 - 8:.2f}" y="72" width="{box_w:.2f}" height="{bot - 58:.2f}" rx="8" fill="{tk["panel"]}" stroke="{tk["border"]}"/>')
        show_st = bool(st) and box_w >= 135.0
        avail = max(40.0, box_w - (72.0 if show_st else 16.0))
        max_chars = max(5, int(avail / 9.5))
        raw_lbl = str(node.get("label") or uid)
        short_lbl = raw_lbl if len(raw_lbl) <= max_chars else raw_lbl[:max_chars - 1] + "…"
        svg.append(f'<text x="{x0:.2f}" y="90" font-size="11.5" font-weight="700" fill="{tk["text"]}">{escape(short_lbl)}</text>')
        if show_st:
            svg.append(f'<text x="{x1:.2f}" y="90" text-anchor="end" font-size="10" fill="{tk["muted"]}">{escape(st)}</text>')

    # Optical axis
    svg.append(f'<line x1="{left - 10}" y1="{cy:.2f}" x2="{right + 10}" y2="{cy:.2f}" stroke="{tk["grid"]}" stroke-dasharray="6 4"/>')

    # Beam traces (cold-cavity silver/white, propagated spectral wavelength colors)
    legend_seen = {}
    for tr in traces:
        is_preview = "cavity" in str(tr["basis"]).lower()
        col = tk["cavity"] if is_preview else wavelength_color(tr["wavelength_nm"], theme=theme)
        legend_seen[tr["label"]] = col
        u = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {cy - r * beam_scale:.2f}" for j, (z, r) in enumerate(tr["pts_t"]))
        l_rev = " ".join(f"L {xz(z):.2f} {cy + r * beam_scale:.2f}" for z, r in reversed(tr["pts_t"]))
        l_fwd = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {cy + r * beam_scale:.2f}" for j, (z, r) in enumerate(tr["pts_t"]))
        svg.append(f'<path d="{u} {l_rev} Z" fill="{col}" fill-opacity="0.20" stroke="none"/>')
        svg.append(f'<path d="{u}" fill="none" stroke="{col}" stroke-width="2"/>')
        svg.append(f'<path d="{l_fwd}" fill="none" stroke="{col}" stroke-width="2"/>')

    # Elements inside each section
    for node in layouts:
        off = offsets[node["uid"]]
        elems = ((node.get("project") or {}).get("system") or {}).get("elements") or []
        prev_x = -1e9
        stagger = 0
        for el, za, zb in _element_positions(elems):
            x0, x1 = xz(off + za), xz(off + zb)
            cx = 0.5 * (x0 + x1)
            y_off = 0.0
            if abs(cx - prev_x) < 62:
                stagger = (stagger + 1) % 2
                y_off = -13.0 if stagger == 1 else 0.0
            prev_x = cx
            _draw_element_glyph(svg, el, x0, x1, cy, half_h * 0.85, tk, y_off)

    # Bottom wavelength legend strip
    ly = H - 24
    lx = 28
    for label, col in list(legend_seen.items())[:6]:
        svg.append(f'<line x1="{lx}" y1="{ly - 4}" x2="{lx + 20}" y2="{ly - 4}" stroke="{col}" stroke-width="3"/>')
        svg.append(f'<text x="{lx + 26}" y="{ly}" font-size="11" fill="{tk["text"]}">{escape(label[:22])}</text>')
        lx += 162
    svg.append("</svg>")
    return "\n".join(svg)


def render_chain_profile(graph: dict, chain_run: dict, *, theme: str = "light", title: str | None = None) -> str | None:
    """Render a multi-wavelength axial beam-radius curve across all spatial segments in a SystemChain."""
    spatial = chain_run.get("spatial") or {}
    offsets = spatial.get("section_origins_mm") or {}
    tk = theme_tokens(theme)
    curves = []
    for seg in spatial.get("segments") or []:
        off = offsets.get(seg.get("node_uid"), 0.)
        wl = seg.get("wavelength_nm")
        col = wavelength_color(wl, theme=theme) if wl else tk["cavity"]
        name = seg.get("channel_uid") or "beam"
        label = f"{name} ({wl:g} nm)" if wl else name
        for axis, symbol in (("tangential", "T"), ("sagittal", "S")):
            points = []
            for sample in seg.get("samples") or []:
                z = sample.get("system_z_mm", off + float(sample.get("z_mm") or 0.))
                r = (sample.get("radii_mm") or {}).get(axis, sample.get("radius_mm"))
                if r is not None and math.isfinite(r) and math.isfinite(z):
                    points.append((z, r))
            if points:
                curves.append((label + " " + symbol, col, points))
    if not curves:
        return None
    all_z = [z for _, _, pts in curves for z, _ in pts]
    all_r = [r for _, _, pts in curves for _, r in pts]
    z_min, z_max = min(all_z), max(all_z)
    r_max = max(all_r) * 1.08 or 1.0
    if z_max <= z_min:
        z_max = z_min + 1.0

    left, top, width, height = 96, 92, 704, 232
    heading = title or f"{graph.get('title') or 'System Chain'} — Multi-Wavelength Beam Radius"

    def xy(z, r):
        return left + width * (z - z_min) / (z_max - z_min), top + height * (1.0 - r / r_max)

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 848 400" role="img" font-family="system-ui, sans-serif">',
        f'<title>{escape(heading)}</title>',
        f'<rect width="848" height="400" rx="12" fill="{tk["bg"]}"/>',
        f'<text x="{left}" y="33" font-size="18" font-weight="700" fill="{tk["text"]}">{escape(heading[:58])}</text>',
        f'<text x="{left}" y="67" font-size="12.5" fill="{tk["muted"]}">Beam radius w (mm)</text>',
    ]
    for i in range(5):
        frac = i / 4.0
        gx = left + width * frac
        gy = top + height * (1.0 - frac)
        svg.append(f'<line x1="{left}" y1="{gy:.2f}" x2="{left + width}" y2="{gy:.2f}" stroke="{tk["grid"]}"/>')
        svg.append(f'<text x="{left - 10}" y="{gy + 4:.2f}" text-anchor="end" font-size="11.5" fill="{tk["muted"]}">{r_max * frac:.4g}</text>')
        svg.append(f'<text x="{gx:.2f}" y="347" text-anchor="middle" font-size="11.5" fill="{tk["muted"]}">{z_min + (z_max - z_min) * frac:.4g}</text>')
    svg.append(f'<path d="M {left} {top} v {height} h {width}" fill="none" stroke="{tk["axis"]}"/>')

    for idx, (lbl, col, pts) in enumerate(curves):
        path = " ".join(f"{'M' if j == 0 else 'L'} {xy(z, r)[0]:.2f} {xy(z, r)[1]:.2f}" for j, (z, r) in enumerate(pts))
        dash = ' stroke-dasharray="5 3"' if lbl.endswith(" S") else ""
        svg.append(f'<path d="{path}" fill="none" stroke="{col}" stroke-width="2.3"{dash}><title>{escape(lbl)}</title></path>')
    for idx, (lbl, col) in enumerate(dict.fromkeys((label, color) for label, color, _ in curves)):
        lx = left + 220 + (idx % 3) * 195
        ly = 56 + (idx // 3) * 18
        svg.append(f'<line x1="{lx}" y1="{ly}" x2="{lx + 18}" y2="{ly}" stroke="{col}" stroke-width="3"/>')
        svg.append(f'<text x="{lx + 24}" y="{ly + 4}" font-size="11" fill="{tk["text"]}">{escape(lbl[:24])}</text>')

    svg.append(f'<text x="448" y="379" text-anchor="middle" font-size="13" fill="{tk["muted"]}">Chain axial coordinate z (mm)</text>')
    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 8. Report-ready overview PNG (layout schematic + zoomed w(z) with callouts)
# =============================================================================
def render_overview_png(project: dict, analysis: dict, *, theme: str = "light", title: str | None = None,
                        lang: str = "zh", dpi: int = 200) -> bytes | None:
    """Single high-resolution PNG combining the bench schematic and an enlarged w(z) chart.

    Uses matplotlib when installed (optional dependency); returns None otherwise so SVG
    outputs remain fully dependency-free."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import patches as mpatches
        from matplotlib.gridspec import GridSpec
    except Exception:
        return None
    model = _layout_model(project, analysis)
    if model is None or not model["t_pts"]:
        return None
    tk = theme_tokens(theme)
    pal = PALETTE_DARK if theme == "dark" else PALETTE_LIGHT
    beam_col = wavelength_color(model["wl"], theme=theme)
    s_col = pal[1]
    placed, n_el = model["placed"], len(model["placed"])
    unit_k, unit = _radius_unit(model["r_max"])
    heading = title or project.get("title") or "BeamWeft"

    rc = {
        "font.sans-serif": ["Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "Source Han Sans SC", "SimHei", "DejaVu Sans"],
        "axes.unicode_minus": False, "font.size": 10,
        "axes.facecolor": tk["panel"], "figure.facecolor": tk["bg"], "savefig.facecolor": tk["bg"],
        "text.color": tk["text"], "axes.labelcolor": tk["text"], "xtick.color": tk["muted"], "ytick.color": tk["muted"],
        "axes.edgecolor": tk["border"],
    }
    with matplotlib.rc_context(rc):
        fig = plt.figure(figsize=(16, 10.6))
        gs = GridSpec(2, 1, height_ratios=[1.0, 1.25], hspace=0.22, left=0.06, right=0.93, top=0.915, bottom=0.07)
        fig.suptitle(heading, fontsize=16, fontweight="bold", y=0.975)
        fig.text(0.5, 0.937, _summary_line(model, lang), ha="center", fontsize=11, color=tk["muted"])

        # ---------- Schematic ----------
        ax = fig.add_subplot(gs[0, 0])
        ax.set_xlim(-2, 102)
        ax.set_ylim(-2.25, 2.55)
        ax.axis("off")
        zb, xb, compressed = _visual_breakpoints(placed, model["z_min"], model["z_max"], 100.0, medium_px=4.2, space_px=2.8)

        def X(z):
            return np.interp(z, zb, xb)

        bscale = 0.72 / model["r_ref"]
        ax.axhline(0, color=tk["grid"], lw=1.0, ls=(0, (6, 4)), zorder=0)
        for iname, iwl, pts in model["incident"]:
            z = np.array([p[0] for p in pts]); r = np.array([p[1] for p in pts])
            c = wavelength_color(iwl, theme=theme)
            ax.fill_between(X(z), -r * bscale, r * bscale, color=c, alpha=0.16, lw=0)
            ax.plot(X(z), r * bscale, color=c, lw=1.4); ax.plot(X(z), -r * bscale, color=c, lw=1.4)
        tz = np.array([p[0] for p in model["t_pts"]]); tr = np.array([p[1] for p in model["t_pts"]])
        ax.fill_between(X(tz), -tr * bscale, tr * bscale, color=beam_col, alpha=0.26, lw=0, zorder=2, label=_t(lang, "beam"))
        ax.fill_between(X(tz), -tr * CORE90 * bscale, tr * CORE90 * bscale, color=beam_col, alpha=0.55, lw=0, zorder=3, label=_t(lang, "core"))
        ax.plot(X(tz), tr * bscale, color=beam_col, lw=1.8, zorder=3)
        ax.plot(X(tz), -tr * bscale, color=beam_col, lw=1.8, zorder=3)
        if model["s_distinct"]:
            sz = np.array([p[0] for p in model["s_pts"]]); sr = np.array([p[1] for p in model["s_pts"]])
            ax.plot(X(sz), sr * bscale, color=s_col, lw=1.3, ls="--", zorder=3, label="S")
            ax.plot(X(sz), -sr * bscale, color=s_col, lw=1.3, ls="--", zorder=3)

        label_req = []
        H = 1.0
        for idx, (el, za, zb_) in enumerate(placed):
            x0, x1 = float(X(za)), float(X(zb_))
            kind = el.get("kind")
            top_y = H
            if kind == "space" and _is_medium(el) and x1 > x0:
                ax.add_patch(mpatches.FancyBboxPatch((x0, -0.82), x1 - x0, 1.64, boxstyle="round,pad=0,rounding_size=0.12",
                                                     fc=tk["crystal_fill"], ec=tk["crystal_stroke"], lw=1.6, alpha=0.85, zorder=4))
                top_y = 0.82
            elif kind == "mirror":
                R = el.get("radius_mm")
                sag = 0.0 if R is None else (0.55 if float(R) > 0 else -0.55)
                if idx == 0 and n_el > 1:
                    sag = -sag
                t = np.linspace(-1, 1, 60)
                xs = x0 + sag * (1 - t ** 2) * 0.5 - sag * 0.15
                ax.plot(xs, t * H, color=tk["mirror"], lw=3.4, solid_capstyle="round", zorder=5)
                back = -0.35 if idx == n_el - 1 and n_el > 1 else 0.35
                if abs(sag) < 1e-9:
                    for yk in np.linspace(-0.9, 0.9, 9):
                        ax.plot([x0 - back * 0.3, x0 - back], [yk, yk - 0.1], color=tk["mirror_back"], lw=0.8, zorder=4)
            elif kind == "lens":
                f = el.get("focal_mm")
                t = np.linspace(-1, 1, 60)
                bulge = 0.55 if (f is None or float(f) >= 0) else -0.3
                xs_r = x0 + 0.12 + bulge * (1 - t ** 2)
                xs_l = x0 - 0.12 - bulge * (1 - t ** 2)
                ax.fill(np.concatenate([xs_r, xs_l[::-1]]), np.concatenate([t, t[::-1]]) * 0.92,
                        fc=tk["lens"], ec=tk["lens"], alpha=0.35, lw=1.6, zorder=5)
            elif kind in {"thick_lens", "grin"}:
                w = max(x1 - x0, 0.9)
                t = np.linspace(-1, 1, 60)
                r1, r2 = el.get("front_radius_mm"), el.get("back_radius_mm")
                s1 = 0.0 if (kind == "grin" or r1 is None) else (-0.45 if float(r1) > 0 else 0.45)
                s2 = 0.0 if (kind == "grin" or r2 is None) else (-0.45 if float(r2) > 0 else 0.45)
                xl = x0 + s1 * (1 - t ** 2); xr = x0 + w + s2 * (1 - t ** 2)
                fc = tk["grin_fill"] if kind == "grin" else tk["lens"]
                ec = tk["grin_stroke"] if kind == "grin" else tk["lens"]
                ax.fill(np.concatenate([xl, xr[::-1]]), np.concatenate([t, t[::-1]]) * 0.8, fc=fc, ec=ec,
                        alpha=0.45 if kind == "grin" else 0.32, lw=1.5, zorder=5)
                top_y = 0.8
            ap = el.get("clear_aperture")
            if isinstance(ap, dict) and ap.get("width_mm"):
                gap = 0.5 * float(ap["width_mm"]) * bscale
                if gap < 0.98:
                    for ya, yb in ((gap, 1.02), (-1.02, -gap)):
                        ax.add_patch(mpatches.Rectangle((x0 - 0.22, ya), 0.44, yb - ya, fc=tk["aperture"], ec="none", zorder=6))
                    label_req.append((x0, 1.02, [f'{_t(lang, "aperture")} Ø{float(ap["width_mm"]):g} mm'], tk["aperture"]))
            if kind != "space" or _is_medium(el):
                label_req.append(((x0 + x1) / 2 if x1 > x0 else x0, top_y, [_display_name(el), _element_spec(el, lang)], tk["text"]))

        unit_per_px = 104.0 / (16 * 0.87 * 72)  # axis units per point at this figure size
        widths = [max(_text_width(l[0], 9.5), _text_width(l[-1], 8.5)) * unit_per_px + 1.2 for _, _, l, _ in label_req]
        levels = _place_levels([(x, w) for (x, _, _, _), w in zip(label_req, widths)], levels=3, gap=0.4)
        for (x, ty, lines, col), lv in zip(label_req, levels):
            yl = 1.32 + lv * 0.42
            ax.plot([x, x], [ty + 0.03, yl - 0.05], color=tk["axis"], lw=0.7, ls=(0, (2, 2)), zorder=6)
            ax.text(x, yl, "\n".join(lines), ha="center", va="bottom", fontsize=8.8, color=col, zorder=7,
                    linespacing=1.15, bbox=dict(boxstyle="round,pad=0.25", fc=tk["panel"], ec=tk["border"], alpha=0.96))

        for w in (model["t_plane"].get("waists") or [])[:4]:
            if w.get("z_mm") is not None and w.get("radius_mm") is not None:
                xw = float(X(float(w["z_mm"])))
                ax.scatter([xw], [0], s=36, color=tk["waist"], zorder=8, edgecolors=tk["panel"], linewidths=1.2)
                ax.text(xw + 0.5, -1.1, f'{_t(lang, "waist")} {float(w["radius_mm"]) * unit_k:.4g} {unit}',
                        ha="left", va="top", fontsize=9, fontweight="bold", color=tk["waist"], zorder=8)
        zl, rl = model["t_pts"][-1]
        ax.text(float(X(zl)) - 0.6, -1.1, f"w = {rl * unit_k:.4g} {unit}", ha="right", va="top",
                fontsize=9, fontweight="bold", color=tk["waist"], zorder=8)

        dims = [(float(X(za)), float(X(zb_)), f"{zb_ - za:g} mm") for el, za, zb_ in placed if zb_ - za > 1e-9]
        dl = _place_levels([((a + b) / 2, _text_width(t, 9) * unit_per_px + 0.6) for a, b, t in dims], levels=2, gap=0.2)
        for (a, b, txt), lv in zip(dims, dl):
            y = -1.42 - lv * 0.38
            ax.annotate("", xy=(a, y), xytext=(b, y), arrowprops=dict(arrowstyle="<->", color=tk["axis"], lw=1.0, shrinkA=0, shrinkB=0))
            ax.plot([a, a], [y - 0.07, y + 0.12], color=tk["axis"], lw=0.7); ax.plot([b, b], [y - 0.07, y + 0.12], color=tk["axis"], lw=0.7)
            ax.text((a + b) / 2, y - 0.07, txt, ha="center", va="top", fontsize=9, fontweight="bold", color=tk["text"])
        ax.legend(loc="upper left", bbox_to_anchor=(0.0, 1.06), ncol=3, fontsize=9, frameon=True, facecolor=tk["panel"], edgecolor=tk["border"])
        if compressed:
            ax.text(101, -2.2, _t(lang, "axis_note"), ha="right", va="bottom", fontsize=8.5, color=tk["muted"], style="italic")

        # ---------- Enlarged w(z) ----------
        ax2 = fig.add_subplot(gs[1, 0])
        all_r = tr if not model["s_distinct"] else np.concatenate([tr, sr])
        r_lo, r_hi = float(all_r.min()), float(all_r.max())
        span = max(r_hi - r_lo, 1e-12)
        if r_lo > 0.35 * r_hi:
            y_lo = max(0.0, r_lo - 0.18 * span - 0.004 * r_hi); y_hi = r_hi + 0.55 * span + 0.004 * r_hi
        else:
            y_lo, y_hi = 0.0, r_hi * 1.25
        for el, za, zb_ in placed:
            if zb_ - za > 1e-9 and _is_medium(el):
                ax2.axvspan(za, zb_, color=tk["crystal_fill"], alpha=0.8, zorder=0)
                near_end = zb_ >= tz.max() - 0.08 * ((tz.max() - tz.min()) or 1.0)
                ax2.text(za if near_end else zb_, 0.985, (_display_name(el, 18) + " ") if near_end else (" " + _display_name(el, 18)),
                         transform=ax2.get_xaxis_transform(), ha="right" if near_end else "left", va="top",
                         fontsize=8.5, color=tk["crystal_stroke"])
        ax2.plot(tz, tr * unit_k, color=beam_col, lw=3.0, zorder=4,
                 label=_t(lang, "tangential") if model["s_distinct"] else _t(lang, "ts_equal"))
        ax2.fill_between(tz, y_lo * unit_k, tr * unit_k, color=beam_col, alpha=0.10, zorder=1)
        if model["s_distinct"]:
            ax2.plot(sz, sr * unit_k, color=s_col, lw=2.2, ls="--", zorder=4, label=_t(lang, "sagittal"))
        markers = _profile_markers(model, analysis)
        mw = [_text_width(f"w = {m['r'] * unit_k:.4g} {unit}", 9.5) for m in markers]
        span_z = (tz.max() - tz.min()) or 1.0
        px_per_mm = (16 * 0.87 * 72) / span_z
        lv2 = _place_levels([(m["z"] * px_per_mm, w + 10) for m, w in zip(markers, mw)], levels=3, gap=4)
        for m, lv in zip(markers, lv2):
            col = tk["waist"] if m["kind"] == "waist" else beam_col
            ax2.scatter([m["z"]], [m["r"] * unit_k], s=48 if m["kind"] != "sample" else 30, color=col, zorder=6,
                        edgecolors=tk["panel"], linewidths=1.2)
            head = (_t(lang, "waist") + " · ") if m["kind"] == "waist" else ""
            frac = (m["z"] - tz.min()) / span_z
            ha, dx = ("left", 6) if frac < 0.06 else (("right", -6) if frac > 0.94 else ("center", 0))
            ax2.annotate(f"{head}z = {m['z']:.4g} mm\nw = {m['r'] * unit_k:.4g} {unit}", xy=(m["z"], m["r"] * unit_k),
                         xytext=(dx, 26 + lv * 38), textcoords="offset points", ha=ha, va="bottom", fontsize=9,
                         fontweight="bold", color=col, zorder=7,
                         bbox=dict(boxstyle="round,pad=0.25", fc=tk["panel"], ec=col, alpha=0.95, lw=0.8),
                         arrowprops=dict(arrowstyle="-", color=col, lw=0.9, alpha=0.8))
        ax2.set_xlim(tz.min() - 0.015 * span_z, tz.max() + 0.015 * span_z)
        ax2.set_ylim(y_lo * unit_k, y_hi * unit_k)
        ax2.set_xlabel(_t(lang, "z_axis"), fontsize=11)
        ax2.set_ylabel(f'{_t(lang, "radius")} ({unit})', fontsize=11)
        ax2.grid(True, ls="--", alpha=0.45, color=tk["grid"])
        ax2.minorticks_on()
        ax2.grid(True, which="minor", ls=":", alpha=0.25, color=tk["grid"])
        sec = ax2.secondary_yaxis("right", functions=(lambda v: 2 * v, lambda v: v / 2))
        sec.set_ylabel(f'{_t(lang, "diameter")} ({unit})', fontsize=11)
        ax2.legend(loc="lower right", bbox_to_anchor=(1.0, 1.02), ncol=2, fontsize=9.5,
                   facecolor=tk["panel"], edgecolor=tk["border"], frameon=True)
        ax2.set_title(_t(lang, "profile"), fontsize=12.5, fontweight="bold", loc="left", pad=10)

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi)
        plt.close(fig)
    return buf.getvalue()


# =============================================================================
# 9. Full-Chain Report Overview PNG (multi-section schematic + w(z) + 2D spot)
# =============================================================================
def render_chain_overview_png(graph: dict, chain_run: dict, receivers: list[dict] | None = None, *,
                              theme: str = "dark", title: str | None = None, lang: str = "zh",
                              dpi: int = 200) -> bytes | None:
    """High-resolution 3-panel report PNG for a multi-section SystemChain:
    Top: unfolded multi-section optical bench with spectral-colored envelopes.
    Bottom-left: multi-wavelength axial beam radius w(z) across all sections.
    Bottom-right: 2D receiver transverse irradiance heatmap (if available)."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import patches as mpatches
        from matplotlib.gridspec import GridSpec
    except Exception:
        return None

    layouts, offsets, total_z = _chain_layout_offsets(graph)
    if not layouts:
        return None
    tk = theme_tokens(theme)
    segments = (chain_run.get("spatial") or {}).get("segments") or []

    physical_offsets = (chain_run.get("spatial") or {}).get("section_origins_mm") or {}

    # Collect global-z spatial traces grouped cleanly by wavelength & channel
    traces = []
    max_r = 0.05
    for seg in segments:
        off = offsets.get(seg.get("node_uid"), 0.0)
        wl = seg.get("wavelength_nm")
        basis = str(seg.get("basis") or "")
        pts_t, pts_s, physical_z = [], [], []
        for s in seg.get("samples") or []:
            z = off + float(s.get("z_mm") or 0.0)
            rad = s.get("radii_mm")
            if isinstance(rad, dict) and rad.get("tangential") is not None:
                rt = float(rad["tangential"])
                rs = float(rad.get("sagittal") or rt)
            elif s.get("radius_mm") is not None:
                rt = rs = float(s["radius_mm"])
            else:
                continue
            if math.isfinite(rt) and math.isfinite(rs):
                physical_z.append(s.get("system_z_mm", physical_offsets.get(seg.get("node_uid"), 0.) + float(s.get("z_mm") or 0.)))
                pts_t.append((z, rt))
                pts_s.append((z, rs))
                max_r = max(max_r, rt, rs)
        if len(pts_t) >= 2:
            traces.append({
                "node_uid": seg.get("node_uid"),
                "channel": str(seg.get("channel_uid") or "beam"),
                "wl": float(wl) if wl else None,
                "basis": basis,
                "pts_t": pts_t,
                "pts_s": pts_s, "physical_z": physical_z,
            })

    # Pick first valid 2D receiver raster if supplied
    rec_spec = None
    rec_data = None
    for item in (receivers or []):
        sp = extract_raster_2d(item)
        if sp is not None:
            rec_spec = sp
            rec_data = item
            break

    # Extract key scalar telemetry from chain nodes for subtitle
    telem = [f"{len(layouts)} 段光路", f"{len(graph.get('nodes') or [])} 个计算节点"]
    for step in chain_run.get("nodes") or []:
        outs = step.get("outputs") or {}
        if "pump_power_w" in outs and isinstance(outs["pump_power_w"], dict) and outs["pump_power_w"].get("value"):
            telem.append(f"Pump {float(outs['pump_power_w']['value']):.3g} W")
        if "rows.0.cycle_average_w" in outs and isinstance(outs["rows.0.cycle_average_w"], dict) and outs["rows.0.cycle_average_w"].get("value"):
            cw_v = float(outs["rows.0.cycle_average_w"]["value"])
            telem.append(f"Osc {cw_v:.3g} W")
        if "energy_j" in outs and isinstance(outs["energy_j"], dict) and outs["energy_j"].get("value"):
            ej = float(outs["energy_j"]["value"])
            conds = ((outs["energy_j"].get("port") or {}).get("condition_values") or {})
            ewl = conds.get("optics.vacuum-wavelength.nm") or (rec_spec.get("wavelength_nm") if rec_spec else None)
            epfx = f"{float(ewl):.1f} nm" if ewl else ("输出" if lang == "zh" else "Out")
            telem.append(f"{epfx} {ej * 1e6:.4g} µJ" if ej < 1e-3 else f"{epfx} {ej * 1e3:.4g} mJ")
        if "average_power_w" in outs and isinstance(outs["average_power_w"], dict) and outs["average_power_w"].get("value"):
            pw = float(outs["average_power_w"]["value"])
            telem.append(f"Avg {pw * 1e3:.4g} mW" if pw < 1.0 else f"Avg {pw:.4g} W")

    unit_k, unit = _radius_unit(max_r)
    heading = title or graph.get("title") or "BeamWeft Full-Chain Optical System"

    # Build piecewise visual coordinate map across all sections for crisp element separation
    all_placed = []
    for node in layouts:
        off = offsets[node["uid"]]
        elems = ((node.get("project") or {}).get("system") or {}).get("elements") or []
        for el, za, zb in _element_positions(elems):
            all_placed.append((node["uid"], el, off + za, off + zb))
    zb_map, xb_map, _ = _visual_breakpoints(
        [(el, za, zb) for _, el, za, zb in all_placed],
        0.0, total_z, 100.0, medium_px=4.8, space_px=2.6,
    )

    def X(z):
        return np.interp(z, zb_map, xb_map)

    bg_fig = "#070b0a" if theme == "dark" else tk["bg"]
    bg_ax = "#0c1210" if theme == "dark" else tk["panel"]
    edge_ax = "#22322b" if theme == "dark" else tk["border"]
    accent_c = "#c7fc63" if theme == "dark" else "#0d826c"

    rc = {
        "font.sans-serif": ["Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "SimHei", "DejaVu Sans"],
        "axes.unicode_minus": False, "font.size": 10,
        "axes.facecolor": bg_ax, "figure.facecolor": bg_fig, "savefig.facecolor": bg_fig,
        "text.color": tk["text"], "axes.labelcolor": tk["text"],
        "xtick.color": tk["muted"], "ytick.color": tk["muted"],
        "axes.edgecolor": edge_ax,
    }
    with matplotlib.rc_context(rc):
        fig = plt.figure(figsize=(16.5, 10.4))
        gs = GridSpec(2, 2, height_ratios=[1.05, 1.15], width_ratios=[1.55, 1.0] if rec_spec else [1.0, 0.001],
                      hspace=0.28, wspace=0.20, left=0.055, right=0.955, top=0.90, bottom=0.075)
        fig.suptitle(heading, fontsize=16.5, fontweight="bold", y=0.968, color=tk["text"])
        fig.text(0.5, 0.928, "  ·  ".join(telem), ha="center", fontsize=10.5, color=accent_c if theme == "dark" else tk["muted"])

        # ---------- Panel 1: Full-Chain Unfolded Optical Bench ----------
        ax = fig.add_subplot(gs[0, :])
        ax.set_xlim(-5.5, 105.0)
        ax.set_ylim(-2.45, 2.55)
        ax.axis("off")
        ax.add_patch(mpatches.FancyBboxPatch((-5.0, -2.30), 109.5, 4.75, boxstyle="round,pad=0,rounding_size=0.35",
                                             fc=bg_ax, ec=edge_ax, lw=1.1, zorder=0))

        # Section frame bands & non-overlapping staggered bottom stage labels
        unit_per_px = 105.0 / (16.5 * 0.90 * 72)
        stage_labels = []
        for s_idx, node in enumerate(layouts):
            off = offsets[node["uid"]]
            elems = ((node.get("project") or {}).get("system") or {}).get("elements") or []
            span = max(sum(float(e.get("length_mm") or 0.0) for e in elems), 20.0)
            sx0, sx1 = float(X(off)) - 1.1, float(X(off + span)) + 1.1
            band_fc = "#101916" if theme == "dark" else "#f4f7f5"
            ax.add_patch(mpatches.FancyBboxPatch((sx0, -1.36), sx1 - sx0, 3.28,
                                                 boxstyle="round,pad=0,rounding_size=0.22",
                                                 fc=band_fc, ec=edge_ax, lw=0.9, ls="--", alpha=0.85, zorder=1))
            sec_lbl = str(node.get("label") or node["uid"])
            full_stage_txt = f"STAGE {s_idx + 1:02d} · {sec_lbl}"
            if len(full_stage_txt) > 22:
                full_stage_txt = full_stage_txt[:21] + "…"
            cx_s = 0.5 * (sx0 + sx1)
            est_w = _text_width(full_stage_txt, 8.8) * unit_per_px + 2.0
            stage_labels.append((cx_s, sx0, sx1, full_stage_txt, est_w))
        stage_levels = _place_levels([(cx_s, w) for cx_s, _, _, _, w in stage_labels], levels=3, gap=1.0)
        for (cx_s, sx0, sx1, full_stage_txt, est_w), lv in zip(stage_labels, stage_levels):
            yl_s = -1.52 - lv * 0.34
            lx_s = min(max(cx_s, est_w * 0.5 - 3.5), 103.0 - est_w * 0.5)
            ax.plot([cx_s, lx_s], [-1.36, yl_s + 0.14], color=edge_ax, lw=0.7, ls=(0, (2, 2)), zorder=1)
            ax.text(lx_s, yl_s, full_stage_txt, ha="center", va="top",
                    fontsize=8.4, fontweight="bold", color=accent_c if theme == "dark" else tk["muted"], zorder=2)

        ax.axhline(0, color=tk["grid"], lw=0.9, ls=(0, (6, 4)), zorder=1)

        # Spectral-colored beam envelopes
        bscale = 0.78 / max_r
        wl_seen = {}
        for tr in traces:
            wl = tr["wl"]
            col = wavelength_color(wl, theme=theme)
            lbl = f"{wl:g} nm" if wl else tr["channel"]
            zs = np.array([p[0] for p in tr["pts_t"]])
            rs = np.array([p[1] for p in tr["pts_t"]])
            xs = X(zs)
            ax.fill_between(xs, -rs * bscale, rs * bscale, color=col, alpha=0.22, lw=0, zorder=2)
            ax.fill_between(xs, -rs * CORE90 * bscale, rs * CORE90 * bscale, color=col, alpha=0.38, lw=0, zorder=2)
            kw = {"label": lbl} if lbl not in wl_seen else {}
            wl_seen[lbl] = col
            ax.plot(xs, rs * bscale, color=col, lw=1.9, zorder=3, **kw)
            ax.plot(xs, -rs * bscale, color=col, lw=1.9, zorder=3)

        # Element glyphs & non-overlapping top labels
        label_req = []
        for idx, (_, el, za, zb_) in enumerate(all_placed):
            x0, x1 = float(X(za)), float(X(zb_))
            kind = el.get("kind")
            top_y = 0.96
            if kind == "space" and _is_medium(el) and x1 > x0:
                ax.add_patch(mpatches.FancyBboxPatch((x0, -0.78), x1 - x0, 1.56,
                                                     boxstyle="round,pad=0,rounding_size=0.10",
                                                     fc=tk["crystal_fill"], ec=tk["crystal_stroke"],
                                                     lw=1.5, alpha=0.78, zorder=4))
                top_y = 0.78
            elif kind == "mirror":
                R = el.get("radius_mm")
                sag = 0.0 if R is None else (0.45 if float(R) > 0 else -0.45)
                t = np.linspace(-1, 1, 48)
                ax.plot(x0 + sag * (1 - t ** 2) * 0.5, t * 0.96, color=tk["mirror"], lw=3.0, solid_capstyle="round", zorder=5)
            elif kind == "lens":
                f = el.get("focal_mm")
                t = np.linspace(-1, 1, 48)
                bulge = 0.45 if (f is None or float(f) >= 0) else -0.25
                xr = x0 + 0.1 + bulge * (1 - t ** 2)
                xl = x0 - 0.1 - bulge * (1 - t ** 2)
                ax.fill(np.concatenate([xr, xl[::-1]]), np.concatenate([t, t[::-1]]) * 0.88,
                        fc=tk["lens"], ec=tk["lens"], alpha=0.36, lw=1.5, zorder=5)
            elif kind in {"thick_lens", "grin"}:
                w = max(x1 - x0, 0.9)
                ax.add_patch(mpatches.Rectangle((x0, -0.78), w, 1.56, fc=tk["lens"], ec=tk["lens"], alpha=0.30, lw=1.4, zorder=4))
                top_y = 0.78
            elif kind != "space":
                ax.plot([x0, x0], [-0.88, 0.88], color=tk["aperture"], lw=1.8, ls=(0, (3, 2)), zorder=5)
                top_y = 0.88
            if kind != "space" or _is_medium(el):
                cx = 0.5 * (x0 + x1) if x1 > x0 else x0
                label_req.append((cx, top_y, [_display_name(el, 15), _element_spec(el, lang)], tk["text"]))

        unit_per_px = 105.0 / (16.5 * 0.90 * 72)
        widths = [max(_text_width(l[0], 8.6), _text_width(l[-1], 7.8)) * unit_per_px + 1.0 for _, _, l, _ in label_req]
        levels = _place_levels([(x, w) for (x, _, _, _), w in zip(label_req, widths)], levels=3, gap=0.35)
        for (x, ty, lines, col), lv in zip(label_req, levels):
            yl = 1.12 + lv * 0.42
            lx = min(max(x, 1.5), 98.5)
            ax.plot([x, lx], [ty + 0.03, yl - 0.04], color=tk["axis"], lw=0.65, ls=(0, (2, 2)), zorder=6)
            ax.text(lx, yl, "\n".join(lines), ha="center", va="bottom", fontsize=7.8, color=col, zorder=7,
                    linespacing=1.12, bbox=dict(boxstyle="round,pad=0.22", fc=bg_fig, ec=edge_ax, alpha=0.95))

        if wl_seen:
            ax.legend(loc="upper right", bbox_to_anchor=(0.99, 0.99), ncol=max(1, len(wl_seen)), fontsize=9.0,
                      facecolor=bg_fig, edgecolor=edge_ax, frameon=True)

        # ---------- Panel 2 (Bottom-Left): Multi-Wavelength Axial Beam Radius w(z) ----------
        ax2 = fig.add_subplot(gs[1, 0] if rec_spec else gs[1, :])
        for uid, el, za, zb_ in all_placed:
            shift = physical_offsets.get(uid, 0.) - offsets[uid]
            za, zb_ = za + shift, zb_ + shift
            if zb_ - za > 1e-9 and _is_medium(el):
                ax2.axvspan(za, zb_, color=tk["crystal_fill"], alpha=0.38 if theme == "dark" else 0.7, zorder=0)
                ax2.text(0.5 * (za + zb_), 0.97, _display_name(el, 12), transform=ax2.get_xaxis_transform(),
                         ha="center", va="top", fontsize=8.0, color=tk["crystal_stroke"], alpha=0.9)
        plotted_lbl = set()
        for tr in traces:
            wl = tr["wl"]
            col = wavelength_color(wl, theme=theme)
            lbl = f"{wl:g} nm" if wl else tr["channel"]
            zs = np.asarray(tr["physical_z"])
            rs = np.array([p[1] for p in tr["pts_t"]]) * unit_k
            kw = {"label": lbl} if lbl not in plotted_lbl else {}
            plotted_lbl.add(lbl)
            ax2.plot(zs, rs, color=col, lw=2.5, zorder=4, **kw)
            sagittal = np.array([p[1] for p in tr["pts_s"]]) * unit_k
            if not np.allclose(sagittal, rs, rtol=1e-6, atol=0.):
                s_lbl = lbl + " S"
                s_kw = {"label": s_lbl} if s_lbl not in plotted_lbl else {}
                plotted_lbl.add(s_lbl)
                ax2.plot(zs, sagittal, color=col, lw=1.5, ls="--", **s_kw)
            ax2.fill_between(zs, 0, rs, color=col, alpha=0.07, zorder=1)
        if traces:
            extent = max(max(tr["physical_z"]) for tr in traces)
            origin = min(min(tr["physical_z"]) for tr in traces)
            pad = max(extent-origin, 1.) * .015
            ax2.set_xlim(origin-pad, extent+pad)
        ax2.set_ylim(0, max_r * unit_k * 1.22)
        ax2.set_xlabel(_t(lang, "z_axis"), fontsize=10.5)
        ax2.set_ylabel(f"{_t(lang, 'radius')} ({unit})", fontsize=10.5)
        ax2.grid(True, ls="--", alpha=0.35, color=tk["grid"])
        if plotted_lbl:
            ax2.legend(loc="lower right", bbox_to_anchor=(1.0, 1.02), ncol=min(4, len(plotted_lbl)), fontsize=9.0,
                       facecolor=bg_ax, edgecolor=edge_ax, frameon=True)
        ax2.set_title("多波长沿程光束半径 w(z)" if lang == "zh" else "Multi-Wavelength Beam Radius w(z)",
                      fontsize=12, fontweight="bold", loc="left", pad=10)

        # ---------- Panel 3 (Bottom-Right): 2D Receiver Beam Spot Heatmap ----------
        if rec_spec is not None:
            ax3 = fig.add_subplot(gs[1, 1])
            grid = np.nan_to_num(rec_spec["z"], nan=0.0, posinf=0.0, neginf=0.0)
            z_min_v, z_max_v = float(grid.min()), float(grid.max())
            norm = (grid - z_min_v) / (z_max_v - z_min_v if z_max_v > z_min_v else 1.0)
            rgb = _inferno_rgb(norm if rec_spec["y_down"] else norm[::-1, :])
            extent = [rec_spec["x_min"], rec_spec["x_max"], rec_spec["y_min"], rec_spec["y_max"]]
            ax3.imshow(rgb, extent=extent, aspect="equal", interpolation="bilinear")
            radii = rec_spec.get("radii_mm") or {}
            centers = rec_spec.get("centers_mm") or {}
            if isinstance(radii, dict) and radii.get("tangential") and radii.get("sagittal"):
                cx_r = float(centers.get("tangential") or 0.0)
                cy_r = float(centers.get("sagittal") or 0.0)
                rt_r, rs_r = float(radii["tangential"]), float(radii["sagittal"])
                ell = mpatches.Ellipse((cx_r, cy_r), 2.0 * rt_r, 2.0 * rs_r,
                                       fill=False, edgecolor="#38bdf8", lw=1.6, ls="--")
                ax3.add_patch(ell)
                half_fov = max(3.6 * max(rt_r, rs_r), 0.12 * max(rec_spec["x_max"] - rec_spec["x_min"], rec_spec["y_max"] - rec_spec["y_min"]))
                x_lo = max(rec_spec["x_min"], cx_r - half_fov)
                x_hi = min(rec_spec["x_max"], cx_r + half_fov)
                y_lo = max(rec_spec["y_min"], cy_r - half_fov)
                y_hi = min(rec_spec["y_max"], cy_r + half_fov)
                if x_hi > x_lo and y_hi > y_lo:
                    ax3.set_xlim(x_lo, x_hi)
                    ax3.set_ylim(y_lo, y_hi)
            wl_rec = rec_spec.get("wavelength_nm")
            pw_rec = rec_spec.get("power_w")
            rw_rec = radii.get("tangential") if isinstance(radii, dict) else None
            sub3 = []
            if wl_rec:
                sub3.append(f"{float(wl_rec):.2f} nm")
            if rw_rec:
                sub3.append(f"w = {float(rw_rec) * 1000:.1f} µm" if float(rw_rec) < 2 else f"w = {float(rw_rec):.3g} mm")
            if pw_rec:
                sub3.append(f"Peak {float(pw_rec):.4g} W")
            ax3.set_title(("接收面二维光斑 · " if lang == "zh" else "Receiver 2D Spot · ") + " · ".join(sub3),
                          fontsize=11, fontweight="bold", loc="left", pad=10)
            ax3.set_xlabel("x (mm)", fontsize=10)
            ax3.set_ylabel("y (mm)", fontsize=10)

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi)
        plt.close(fig)
    return buf.getvalue()
