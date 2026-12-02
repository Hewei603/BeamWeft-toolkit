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
    stops = SPECTRAL_STOPS if theme == "dark" else SPECTRAL_STOPS_LIGHT
    nm = max(380.0, min(780.0, float(wavelength_nm)))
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
    cur = data
    for part in str(path).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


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


def render_optical_layout(project: dict, analysis: dict, *, theme: str = "light", title: str | None = None) -> str | None:
    """Render an unfolded optical bench schematic with physical element glyphs and beam envelopes."""
    system = project.get("system") or {}
    elements = system.get("elements") or []
    if not elements:
        return None
    tk = theme_tokens(theme)
    mode = analysis.get("mode") or system.get("mode") or "single_pass"
    wl_nm = analysis.get("wavelength_nm") or system.get("wavelength_nm")
    is_cavity = mode in {"standing_wave", "ring"}

    placed = _element_positions(elements)
    z_min = 0.0
    z_max = max((end for _, _, end in placed), default=1.0)

    # Collect primary beam samples and any incident path profiles
    planes = analysis.get("planes") or {}
    t_plane = planes.get("tangential") or {}
    s_plane = planes.get("sagittal") or {}
    t_pts = [(float(p["z_mm"]), float(p["radius_mm"])) for p in (t_plane.get("samples") or []) if "radius_mm" in p]
    s_pts = [(float(p["z_mm"]), float(p["radius_mm"])) for p in (s_plane.get("samples") or []) if "radius_mm" in p]
    t_breaks = set(t_plane.get("profile_breaks") or [])
    s_breaks = set(s_plane.get("profile_breaks") or [])

    incident_curves = []
    inc_by_uid = {p.get("uid"): p for p in (project.get("incident_paths") or [])}
    for path in (analysis.get("sections") or {}).get("paths") or []:
        prof = ((path.get("axes") or {}).get("tangential") or {}).get("profile") or []
        pts = [(float(z), float(r)) for z, r in prof if isinstance(z, (int, float)) and isinstance(r, (int, float))]
        if len(pts) >= 2:
            inc = inc_by_uid.get(path.get("uid"), {})
            inc_wl = inc.get("wavelength_nm")
            incident_curves.append((inc.get("name") or path.get("uid"), inc_wl, pts))
            z_min = min(z_min, min(z for z, _ in pts))
            z_max = max(z_max, max(z for z, _ in pts))

    if z_max <= z_min:
        z_max = z_min + 1.0
    all_r = [r for _, r in t_pts] + [r for _, r in s_pts] + [r for _, _, pts in incident_curves for _, r in pts]
    r_max = max(all_r) if all_r else 1.0
    if r_max <= 0:
        r_max = 1.0

    W, H = 980, 440
    left, right, top, bot = 76, 940, 108, 336
    plot_w = right - left
    cy = 0.5 * (top + bot)
    half_h = 0.5 * (bot - top)
    beam_scale = half_h * 0.72 / r_max

    def xz(z: float) -> float:
        return left + plot_w * (z - z_min) / (z_max - z_min)

    def y_pos(r: float) -> float:
        return cy - r * beam_scale

    def y_neg(r: float) -> float:
        return cy + r * beam_scale

    heading = title or project.get("title") or "BeamWeft Optical Layout"
    beam_col = tk["cavity"] if is_cavity else wavelength_color(wl_nm, theme=theme)
    s_col = "#c084fc" if theme == "dark" else "#7c3aed"
    if not is_cavity and wl_nm:
        s_col = beam_col

    mode_label = {"single_pass": "Single-Pass", "standing_wave": "Standing-Wave Cavity", "ring": "Ring Cavity"}.get(mode, mode)
    wl_badge = f"{wl_nm:g} nm" if wl_nm else "—"
    if is_cavity:
        stable = analysis.get("stable_both_planes")
        stab_txt = "Stable (T & S)" if stable else ("Unstable" if stable is False else "Pending")
    else:
        stab_txt = analysis.get("status", "completed")

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" '
        f'aria-labelledby="title desc" font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
        f'<title id="title">{escape(heading)}</title>',
        f'<desc id="desc">{escape(mode_label)} optical layout and beam envelope ({escape(wl_badge)}).</desc>',
        f'<rect width="{W}" height="{H}" rx="12" fill="{tk["bg"]}"/>',
        f'<rect x="16" y="64" width="{W - 32}" height="{H - 116}" rx="10" fill="{tk["panel"]}" stroke="{tk["border"]}"/>',
        # Header
        f'<text x="28" y="34" font-size="18" font-weight="700" fill="{tk["text"]}">{escape(heading[:58])}</text>',
        f'<text x="28" y="53" font-size="12" fill="{tk["muted"]}">{escape(mode_label)} · λ = {escape(wl_badge)} · {escape(stab_txt)} · Scale ±{r_max:.4g} mm</text>',
    ]

    # Top-right legend
    lx = W - 360
    svg.append(f'<rect x="{lx}" y="18" width="336" height="34" rx="6" fill="{tk["badge_bg"]}" stroke="{tk["border"]}"/>')
    svg.append(f'<line x1="{lx + 14}" y1="35" x2="{lx + 38}" y2="35" stroke="{beam_col}" stroke-width="2.6"/>')
    lbl_primary = "Cold-cavity T" if is_cavity else f"T ({wl_badge})"
    svg.append(f'<text x="{lx + 45}" y="39" font-size="11" fill="{tk["text"]}">{escape(lbl_primary)}</text>')
    svg.append(f'<line x1="{lx + 150}" y1="35" x2="{lx + 174}" y2="35" stroke="{s_col}" stroke-width="2" stroke-dasharray="5 3"/>')
    svg.append(f'<text x="{lx + 181}" y="39" font-size="11" fill="{tk["text"]}">Sagittal S</text>')
    svg.append(f'<circle cx="{lx + 266}" cy="35" r="3.5" fill="{tk["waist"]}"/>')
    svg.append(f'<text x="{lx + 276}" y="39" font-size="11" fill="{tk["text"]}">Waist</text>')

    # Optical axis
    svg.append(f'<line x1="{left - 18}" y1="{cy:.2f}" x2="{right + 12}" y2="{cy:.2f}" stroke="{tk["grid"]}" stroke-width="1.2" stroke-dasharray="6 4"/>')

    # Draw incident beams first (under primary)
    for idx, (iname, iwl, pts) in enumerate(incident_curves):
        icol = wavelength_color(iwl, theme=theme)
        upper = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {y_pos(r):.2f}" for j, (z, r) in enumerate(pts))
        lower = " ".join(f"L {xz(z):.2f} {y_neg(r):.2f}" for z, r in reversed(pts))
        svg.append(f'<path d="{upper} {lower} Z" fill="{icol}" fill-opacity="0.16" stroke="none"/>')
        svg.append(f'<path d="{upper}" fill="none" stroke="{icol}" stroke-width="1.8"/>')
        lower_line = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {y_neg(r):.2f}" for j, (z, r) in enumerate(pts))
        svg.append(f'<path d="{lower_line}" fill="none" stroke="{icol}" stroke-width="1.8"/>')
        zp, rp = pts[len(pts) // 2]
        tag = f"{iname} ({iwl:g}nm)" if iwl else iname
        svg.append(f'<text x="{xz(zp):.2f}" y="{y_neg(rp) + 14:.2f}" text-anchor="middle" font-size="10" font-weight="600" fill="{icol}">{escape(tag[:22])}</text>')

    # Draw primary beam ribbon (T shaded + T outline + S dashed outline)
    for seg in _beam_ribbon_segments(t_pts, t_breaks):
        if len(seg) < 2:
            continue
        upper = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {y_pos(r):.2f}" for j, (z, r) in enumerate(seg))
        lower_rev = " ".join(f"L {xz(z):.2f} {y_neg(r):.2f}" for z, r in reversed(seg))
        lower_fwd = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {y_neg(r):.2f}" for j, (z, r) in enumerate(seg))
        fill_op = "0.22" if theme == "dark" else "0.18"
        # Soft inner core + outer envelope
        core_u = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {y_pos(r * 0.45):.2f}" for j, (z, r) in enumerate(seg))
        core_l = " ".join(f"L {xz(z):.2f} {y_neg(r * 0.45):.2f}" for z, r in reversed(seg))
        svg.append(f'<path d="{upper} {lower_rev} Z" fill="{beam_col}" fill-opacity="{fill_op}" stroke="none"/>')
        svg.append(f'<path d="{core_u} {core_l} Z" fill="{beam_col}" fill-opacity="0.16" stroke="none"/>')
        svg.append(f'<path d="{upper}" fill="none" stroke="{beam_col}" stroke-width="2.1"/>')
        svg.append(f'<path d="{lower_fwd}" fill="none" stroke="{beam_col}" stroke-width="2.1"/>')

    # Draw S outline if distinct from T
    if s_pts and (len(s_pts) != len(t_pts) or any(abs(a[1] - b[1]) > 1e-6 for a, b in zip(t_pts, s_pts))):
        for seg in _beam_ribbon_segments(s_pts, s_breaks):
            if len(seg) < 2:
                continue
            u = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {y_pos(r):.2f}" for j, (z, r) in enumerate(seg))
            l = " ".join(f"{'M' if j == 0 else 'L'} {xz(z):.2f} {y_neg(r):.2f}" for j, (z, r) in enumerate(seg))
            svg.append(f'<path d="{u}" fill="none" stroke="{s_col}" stroke-width="1.6" stroke-dasharray="5 3"/>')
            svg.append(f'<path d="{l}" fill="none" stroke="{s_col}" stroke-width="1.6" stroke-dasharray="5 3"/>')

    # Draw optical elements (stagger nearby labels vertically to prevent collisions)
    prev_label_x = -1e9
    stagger = 0
    for el, za, zb in placed:
        x0, x1 = xz(za), xz(zb)
        cx = 0.5 * (x0 + x1)
        is_labeled = el.get("kind") != "space" or (el.get("n") and float(el["n"]) > 1.0005) or bool(el.get("medium_role"))
        y_off = 0.0
        if is_labeled:
            if abs(cx - prev_label_x) < 68:
                stagger = (stagger + 1) % 2
            else:
                stagger = 0
            y_off = -14.0 if stagger == 1 else 0.0
            prev_label_x = cx
        _draw_element_glyph(svg, el, x0, x1, cy, half_h, tk, y_off)

    # Observation planes
    uid_start = {el.get("uid"): za for el, za, _ in placed if el.get("uid")}
    for plane in project.get("observation_planes") or []:
        zp = None
        if plane.get("position_reference") == "fixed_z" and plane.get("z_mm") is not None:
            zp = float(plane["z_mm"])
        elif plane.get("target_uid") in uid_start:
            zp = uid_start[plane["target_uid"]] + float(plane.get("depth_mm") or 0.0)
        if zp is not None and z_min - 1e-6 <= zp <= z_max + 1e-6:
            xp = xz(zp)
            svg.append(f'<line x1="{xp:.2f}" y1="{top + 6:.2f}" x2="{xp:.2f}" y2="{bot - 6:.2f}" stroke="{tk["plane"]}" stroke-width="1.4" stroke-dasharray="4 3"/>')
            svg.append(f'<text x="{xp:.2f}" y="{bot + 14:.2f}" text-anchor="middle" font-size="9.5" fill="{tk["plane"]}">{escape(str(plane.get("name") or plane.get("uid"))[:14])}</text>')

    # Waist markers
    for w in (t_plane.get("waists") or [])[:4]:
        zw, rw = w.get("z_mm"), w.get("radius_mm")
        if zw is not None and rw is not None and z_min <= float(zw) <= z_max:
            xw = xz(float(zw))
            svg.append(f'<circle cx="{xw:.2f}" cy="{cy:.2f}" r="4" fill="{tk["waist"]}" stroke="{tk["panel"]}" stroke-width="1.5"/>')
            svg.append(f'<text x="{xw:.2f}" y="{bot - 8:.2f}" text-anchor="middle" font-size="10" font-weight="600" fill="{tk["waist"]}">w0={float(rw):.4g} mm @ z={float(zw):.3g}</text>')

    # Axial ruler at bottom of panel
    ruler_y = bot + 26
    svg.append(f'<line x1="{left}" y1="{ruler_y}" x2="{right}" y2="{ruler_y}" stroke="{tk["axis"]}" stroke-width="1.2"/>')
    for i in range(6):
        frac = i / 5.0
        tx = left + plot_w * frac
        zv = z_min + (z_max - z_min) * frac
        svg.append(f'<line x1="{tx:.2f}" y1="{ruler_y - 4}" x2="{tx:.2f}" y2="{ruler_y + 4}" stroke="{tk["axis"]}" stroke-width="1.2"/>')
        svg.append(f'<text x="{tx:.2f}" y="{ruler_y + 18}" text-anchor="middle" font-size="11" fill="{tk["muted"]}">{zv:.4g}</text>')
    svg.append(f'<text x="{0.5 * (left + right):.2f}" y="{H - 14}" text-anchor="middle" font-size="12" fill="{tk["muted"]}">Unfolded axial position z (mm)</text>')

    # Summary readout bar at bottom-left/right
    t_out = (t_plane.get("output") or {}).get("radius_mm")
    s_out = (s_plane.get("output") or {}).get("radius_mm")
    t_in = (t_plane.get("input") or {}).get("radius_mm")
    stats = [f"w_in={_fmt(t_in)} mm", f"w_out(T/S)={_fmt(t_out)}/{_fmt(s_out)} mm"]
    if is_cavity and "m" in t_plane:
        stats.append(f"m(T/S)={_fmt(t_plane.get('m'))}/{_fmt(s_plane.get('m'))}")
    svg.append(f'<text x="28" y="{H - 14}" font-size="11" fill="{tk["muted"]}">{" · ".join(stats)}</text>')
    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 2. Quantitative Beam Radius Profile (profile.svg)
# =============================================================================
def render_profile(title: str, result: dict, *, theme: str = "light") -> str | None:
    tk = theme_tokens(theme)
    pal = PALETTE_DARK if theme == "dark" else PALETTE_LIGHT
    curves = {}
    for axis, color in (("tangential", pal[0]), ("sagittal", pal[1])):
        plane = (result.get("planes") or {}).get(axis) or {}
        points = [p for p in (plane.get("samples") or []) if "radius_mm" in p]
        if points:
            curves[axis] = (color, points, set(plane.get("profile_breaks") or []))
    if not curves:
        return None

    samples = [point for _, points, _ in curves.values() for point in points]
    length = max(p["z_mm"] for p in samples)
    radius = max(p["radius_mm"] for p in samples)
    left, top, width, height = 96, 92, 704, 232

    def position(point):
        x = left + width * (point["z_mm"] / length if length > 0 else 0)
        y = top + height * (1 - (point["radius_mm"] / radius if radius > 0 else 0))
        return f"{x:.3f} {y:.3f}"

    wl = result.get("wavelength_nm")
    sub = f"λ = {wl:g} nm · " if wl else ""
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 848 400" role="img" '
        f'aria-labelledby="title desc" font-family="system-ui, sans-serif" fill="{tk["text"]}">',
        f'<title id="title">{escape(title)}</title>',
        '<desc id="desc">Beam radius against unfolded axial distance. Lines join available samples only.</desc>',
        f'<rect width="848" height="400" rx="12" fill="{tk["bg"]}"/>',
        f'<text x="{left}" y="33" font-size="19" font-weight="650">{escape(title[:56])}</text>',
        f'<text x="{left}" y="53" font-size="12" fill="{tk["muted"]}">{escape(sub)}Beam radius w(z) along optical path</text>',
        f'<text x="{left}" y="76" font-size="12.5" fill="{tk["muted"]}">Radius (mm)</text>',
    ]
    for i in range(5):
        x = left + width * i / 4
        y = top + height * (1 - i / 4)
        svg.extend([
            f'<path d="M {left} {y:g} h {width}" stroke="{tk["grid"]}"/>',
            f'<text x="{left - 10}" y="{y + 4:g}" text-anchor="end" font-size="12" fill="{tk["muted"]}">{radius * i / 4:.4g}</text>',
        ])
        if length > 0 or i == 0:
            svg.append(f'<text x="{x:g}" y="347" text-anchor="middle" font-size="12" fill="{tk["muted"]}">{length * i / 4:.4g}</text>')
    svg.append(f'<path d="M {left} {top} v {height} h {width}" stroke="{tk["axis"]}" fill="none"/>')
    for i, (axis, (color, points, breaks)) in enumerate(curves.items()):
        dash = ' stroke-dasharray="6 4"' if axis == "sagittal" else ""
        commands = []
        for j, point in enumerate(points):
            xy = position(point)
            if j == 0 or j in breaks:
                commands.extend([f"M {xy}", f"L {xy}"])
            else:
                commands.append(f"L {xy}")
        svg.append(f'<path d="{" ".join(commands)}" stroke="{color}" stroke-width="2.5" stroke-linecap="round" '
                   f'fill="none"{dash}/>')
        x = left + 450 + i * 125
        svg.append(f'<path d="M {x} 68 h 25" stroke="{color}" stroke-width="3"{dash}/>'
                   f'<text x="{x + 32}" y="72" font-size="12">{axis.title()}</text>')
    svg.extend([f'<text x="448" y="379" text-anchor="middle" font-size="13.5" fill="{tk["muted"]}">Unfolded axial distance (mm)</text>',
                '</svg>'])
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
    if isinstance(xs, list) and isinstance(ys, list) and len(xs) == len(ys) and len(xs) >= 2:
        pts = [(float(x), float(y)) for x, y in zip(xs, ys)
               if isinstance(x, (int, float)) and isinstance(y, (int, float))
               and math.isfinite(x) and math.isfinite(y)]
        if len(pts) >= 2:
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
        if len(pts) >= 2:
            return pts
    return []


def render_study_chart(title: str, study, output: dict, *, theme: str = "light") -> str | None:
    """Render a study's declared 1D chart spec into a clean standalone SVG, or None."""
    chart = getattr(study, "chart", None)
    if not chart or not isinstance(chart, (tuple, list)) or len(chart) < 3:
        return None
    tk = theme_tokens(theme)
    pal = PALETTE_DARK if theme == "dark" else PALETTE_LIGHT
    x_label, y_label, specs = chart[0], chart[1], chart[2]
    series = []
    for index, item in enumerate(specs):
        if len(item) < 3:
            continue
        label, x_key, y_key = item[0], item[1], item[2]
        mode = item[3] if len(item) > 3 else "lines"
        pts = _extract_series(output, x_key, y_key)
        if pts:
            series.append((str(label), pal[index % len(pal)], str(mode), pts))
    if not series:
        return None

    all_x = [p[0] for _, _, _, pts in series for p in pts]
    all_y = [p[1] for _, _, _, pts in series for p in pts]
    x_min, x_max = min(all_x), max(all_x)
    y_min, y_max = min(all_y), max(all_y)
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
            f'<text x="{gx:.2f}" y="347" text-anchor="middle" font-size="12" fill="{tk["muted"]}">{xv:.4g}</text>',
        ])
    svg.append(f'<path d="M {left} {top} v {height} h {width}" stroke="{tk["axis"]}" fill="none"/>')

    for i, (label, color, mode, pts) in enumerate(series):
        if "markers" in mode and "lines" not in mode:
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


def render_intensity_2d(data: dict, *, study=None, title: str | None = None, theme: str = "dark") -> tuple[str, bytes] | None:
    """Render a 2D transverse intensity map as BOTH a vector-annotated SVG and a standalone PNG."""
    spec = extract_raster_2d(data, study)
    if spec is None:
        return None
    grid = np.nan_to_num(spec["z"], nan=0.0, posinf=0.0, neginf=0.0)
    z_min, z_max = float(grid.min()), float(grid.max())
    denom = z_max - z_min if z_max > z_min else 1.0
    norm = (grid - z_min) / denom
    # Orient y_up unless y_down is explicitly requested
    display = norm if spec["y_down"] else norm[::-1, :]
    rgb = _inferno_rgb(display)

    # Upscale cleanly for crisp standalone PNG + embedded heatmap
    raw_im = Image.fromarray(rgb, mode="RGB").resize((420, 420), resample=Image.Resampling.NEAREST if grid.shape[0] <= 32 else Image.Resampling.BILINEAR)
    raw_buf = io.BytesIO()
    raw_im.save(raw_buf, format="PNG")
    heatmap_b64 = base64.b64encode(raw_buf.getvalue()).decode("ascii")

    # Build standalone PNG with colorbar + 2-sigma beam ellipse overlay using Pillow
    tk = theme_tokens(theme)
    png_w, png_h = 540, 480
    canvas = Image.new("RGB", (png_w, png_h), tk["bg"])
    canvas.paste(raw_im, (40, 32))
    # Draw colorbar on right
    bar_h = 420
    bar_arr = np.linspace(1.0, 0.0, bar_h)[:, None]
    bar_rgb = _inferno_rgb(np.repeat(bar_arr, 20, axis=1))
    canvas.paste(Image.fromarray(bar_rgb, mode="RGB"), (480, 32))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([39, 31, 460, 452], outline=tk["axis"], width=1)
    draw.rectangle([479, 31, 500, 452], outline=tk["axis"], width=1)
    # Optional 2-sigma ellipse overlay on standalone PNG
    radii = spec.get("radii_mm") or {}
    centers = spec.get("centers_mm") or {}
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
    heading = title or "2D Transverse Beam Intensity"
    meta_parts = []
    if spec.get("wavelength_nm"):
        meta_parts.append(f"λ = {float(spec['wavelength_nm']):g} nm")
    if spec.get("power_w") is not None:
        meta_parts.append(f"P = {float(spec['power_w']):.4g} W")
    if isinstance(radii, dict) and radii.get("tangential"):
        meta_parts.append(f"w_T = {float(radii['tangential']):.4g} mm, w_S = {float(radii.get('sagittal') or radii['tangential']):.4g} mm")
    meta_parts.append(f"Peak = {z_max:.4g}")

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
        st = (node_status.get(uid) or {}).get("model_status") or (node_status.get(uid) or {}).get("status") or ""
        svg.append(f'<rect x="{x0 - 8:.2f}" y="72" width="{x1 - x0 + 16:.2f}" height="{bot - 58:.2f}" rx="8" fill="{tk["panel"]}" stroke="{tk["border"]}"/>')
        svg.append(f'<text x="{x0:.2f}" y="90" font-size="11.5" font-weight="700" fill="{tk["text"]}">{escape(str(node.get("label") or uid)[:26])}</text>')
        if st:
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
    _, offsets, _ = _chain_layout_offsets(graph)
    segments = (chain_run.get("spatial") or {}).get("segments") or []
    tk = theme_tokens(theme)
    curves = []
    for seg in segments:
        off = offsets.get(seg.get("node_uid"), 0.0)
        wl = seg.get("wavelength_nm")
        pts = []
        for s in seg.get("samples") or []:
            z = off + float(s.get("z_mm") or 0.0)
            rad = s.get("radii_mm")
            if isinstance(rad, dict) and rad.get("tangential") is not None:
                r = float(rad["tangential"])
            elif s.get("radius_mm") is not None:
                r = float(s["radius_mm"])
            else:
                continue
            if math.isfinite(r):
                pts.append((z, r))
        if len(pts) >= 2:
            is_preview = "cavity" in str(seg.get("basis") or "").lower()
            col = tk["cavity"] if is_preview else wavelength_color(wl, theme=theme)
            lbl = f"{seg.get('channel_uid') or 'beam'} ({wl:g} nm)" if wl else str(seg.get("channel_uid") or "beam")
            curves.append((lbl, col, pts))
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
        svg.append(f'<path d="{path}" fill="none" stroke="{col}" stroke-width="2.3"/>')
        lx = left + 220 + (idx % 3) * 195
        ly = 56 + (idx // 3) * 18
        svg.append(f'<line x1="{lx}" y1="{ly}" x2="{lx + 18}" y2="{ly}" stroke="{col}" stroke-width="3"/>')
        svg.append(f'<text x="{lx + 24}" y="{ly + 4}" font-size="11" fill="{tk["text"]}">{escape(lbl[:24])}</text>')

    svg.append(f'<text x="448" y="379" text-anchor="middle" font-size="13" fill="{tk["muted"]}">Chain axial coordinate z (mm)</text>')
    svg.append("</svg>")
    return "\n".join(svg)
