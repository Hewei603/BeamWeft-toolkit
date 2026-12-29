"""Batch 1D/2D study parameter sweeps (beamweft_matrix) and simulation-vs-CSV overlay rendering."""
from __future__ import annotations

import copy
import html
import io
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.physics import measurement_data
from app.physics.measurement_data import LENGTH_TO_MM, POWER_SCALE, read_named_csv_columns
from schema_helpers import parse_input_json, check_unit_warnings, format_validation_error, minimal_example_for, suggest_close_names


RUN_MANIFEST_FILES = ("result.json", "model.json", "scan.json", "chain.json", "run.json", "matrix.json")
RUN_SUBDIR_PREFIXES = ("study-", "run-", "scan-", "chain-", "matrix-")


def resolve_run_source(source: str | Path) -> Path:
    """Resolve a saved run directory or file, auto-descending into a unique child run folder when given a parent output dir."""
    src = Path(source).expanduser().resolve()
    if not src.exists():
        raise ValueError(f"Source path not found: {src}")
    if src.is_file():
        return src
    if any((src / name).is_file() for name in RUN_MANIFEST_FILES):
        return src
    children = [p for p in sorted(src.iterdir()) if p.is_dir()]
    prefixed = [
        c for c in children
        if c.name.startswith(RUN_SUBDIR_PREFIXES) and any((c / name).is_file() for name in RUN_MANIFEST_FILES)
    ]
    if len(prefixed) == 1:
        return prefixed[0]
    if len(prefixed) > 1:
        names = ", ".join(c.name for c in prefixed[:8])
        more = f" (+{len(prefixed) - 8} more)" if len(prefixed) > 8 else ""
        raise ValueError(
            f"Directory {src} contains {len(prefixed)} run subdirectories and no top-level result.json; "
            f"pass a specific run folder: [{names}{more}]"
        )
    any_valid = [c for c in children if any((c / name).is_file() for name in RUN_MANIFEST_FILES)]
    if len(any_valid) == 1:
        return any_valid[0]
    if len(any_valid) > 1:
        names = ", ".join(c.name for c in any_valid[:8])
        raise ValueError(
            f"Directory {src} contains {len(any_valid)} candidate run subdirectories; "
            f"pass a specific folder: [{names}]"
        )
    return src


_PRETTY_METRIC_MAP = {
    "output_w": "Output Power (W)",
    "cw_output_w": "CW Output Power (W)",
    "cycle_average_w": "Cycle-Average Output Power (W)",
    "output_power_w": "Output Power (W)",
    "average_power_w": "Average Output Power (W)",
    "pump_w": "Pump Power (W)",
    "pump_power_w": "Pump Power (W)",
    "absorbed_w": "Absorbed Pump Power (W)",
    "heat_w": "Deposited Heat (W)",
    "stimulated_w": "Stimulated Power (W)",
    "thermal_focal_mm": "Thermal Focal Length (mm)",
    "focal_air_mm": "Thermal Focal Length (mm)",
    "thermal_power_dioptres": "Thermal Lens Power (m⁻¹)",
    "power_dioptres": "Thermal Lens Power (m⁻¹)",
    "mode_radius_mm": "Rod Mode Radius w (mm)",
    "output_m2": "Beam Quality M²",
    "m2": "Beam Quality M²",
    "m2_phase_screen": "Thermal Phase-Screen M²",
    "stability_half_trace": "Round-Trip Half-Trace (A+D)/2",
    "stability_equivalent_g_product": "Stability g₁g₂",
    "peak_irradiance_two_way_kw_cm2": "Spatial Peak Irradiance (total, time-averaged, kW/cm²)",
    "peak_irradiance_one_way_kw_cm2": "Spatial Peak Irradiance (1-way, time-averaged, kW/cm²)",
    "circulating_power_two_way_w": "Circulating Power (total, time-averaged, W)",
    "circulating_power_one_way_w": "Circulating Power (1-way, time-averaged, W)",
    "backward_power_at_oc_w": "Backward Power at OC (W)",
    "w_t_um": "Tangential Radius w_T (µm)",
    "w_s_um": "Sagittal Radius w_S (µm)",
    "w_t_mm": "Tangential Radius w_T (mm)",
    "w_s_mm": "Sagittal Radius w_S (mm)",
    "d90_encircled_um": "90% Encircled Diameter d90 (µm)",
    "d90_um": "90% Encircled Diameter d90 (µm)",
    "d_90pct_peak_um": "90% Peak-Intensity Width (µm)",
    "d_fwhm_um": "FWHM Diameter (µm)",
    "d_1e2_um": "1/e² Diameter (µm)",
    "pulse_energy_mj": "Pulse Energy (mJ)",
    "pulse_energy_j": "Pulse Energy (J)",
    "pulse_fwhm_ns": "Pulse Duration FWHM (ns)",
    "fwhm_ns": "Pulse Duration FWHM (ns)",
    "peak_power_w": "Peak Power (W)",
    "threshold_pump_w": "Threshold Pump Power (W)",
    "slope_efficiency": "Slope Efficiency",
    "tem00_roundtrip_diffraction_loss": "TEM₀₀ Round-Trip Diffraction Loss",
    "tem01_star_roundtrip_diffraction_loss": "TEM₀₁* Round-Trip Diffraction Loss",
    "tem10_roundtrip_diffraction_loss": "TEM₁₀ Round-Trip Diffraction Loss",
    "mode_discrimination_loss_diff": "Mode Discrimination ΔL (TEM₀₁* − TEM₀₀)",
    "mode_discrimination_ratio": "Mode Loss Ratio L(TEM₀₁*) / L(TEM₀₀)",
    "output_transmission": "Output Coupler Transmission T_oc",
    "output_coupler_transmission": "Output Coupler Transmission T_oc",
    "roundtrip_passive_loss": "Round-Trip Passive Loss",
    "pump_radius_mm": "Pump Radius w_p (mm)",
    "cavity_length_mm": "Cavity Length (mm)",
    "crystal_start_mm": "Crystal Position z_c (mm)",
    "gain_length_mm": "Crystal Length (mm)",
    "rod_radius_mm": "Rod Radius (mm)",
    "output_radius_mm": "OC Curvature Radius (mm)",
    "input_radius_mm": "HR Curvature Radius (mm)",
    "w_min_um": "Min Pump Radius (µm)",
    "w_min_mm": "Min Pump Radius (mm)",
    "z_min_mm": "Minimum Waist Position z (mm)",
    "w_front_um": "Crystal Front Radius (µm)",
    "w_rear_um": "Crystal Rear Radius (µm)",
    "magnification": "Magnification",
    "z_mm": "Axial Position z (mm)",
    "radius_mm": "Beam Radius (mm)",
    "w_um": "Beam Radius (µm)",
}

_UNIT_SUFFIXES = (
    ("_kw_cm2", "kW/cm²"),
    ("_w_cm2", "W/cm²"),
    ("_w_mm2", "W/mm²"),
    ("_mj_cm2", "mJ/cm²"),
    ("_j_cm2", "J/cm²"),
    ("_mrad", "mrad"),
    ("_urad", "µrad"),
    ("_pct", "%"),
    ("_um", "µm"),
    ("_mm", "mm"),
    ("_nm", "nm"),
    ("_ns", "ns"),
    ("_us", "µs"),
    ("_mj", "mJ"),
    ("_hz", "Hz"),
    ("_w", "W"),
    ("_k", "K"),
)


def _pretty_metric_label(path: str, study=None) -> str:
    """Convert raw JSON metric/axis paths like 'rows.0.probes.0.peak_irradiance_two_way_kw_cm2' into clean labels."""
    raw = str(path or "").strip()
    if not raw:
        return "Value"
    parts = [p for p in raw.split(".") if p and p != "*"]
    leaf = parts[-1] if parts else raw
    if leaf in _PRETTY_METRIC_MAP:
        return _PRETTY_METRIC_MAP[leaf]
    if study is not None and getattr(study, "metrics", None) and leaf in study.metrics:
        return str(study.metrics[leaf])
    stem = leaf
    unit = ""
    for suffix, u in _UNIT_SUFFIXES:
        if stem.endswith(suffix) and len(stem) > len(suffix):
            stem = stem[:-len(suffix)]
            unit = u
            break
    words = [w.upper() if w in {"m2", "oc", "hr", "cw", "shg", "sfg", "thg", "fwhm", "na", "tem00", "tem01", "tem10"} else w.capitalize()
             for w in stem.split("_") if w]
    label = " ".join(words) or leaf
    return f"{label} ({unit})" if unit else label


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", str(text)).strip("_").lower()
    return clean[:48] or "metric"


class MatrixAxis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str = Field(min_length=1, title="扫参字段名（支持点路径，如 'output_transmission' 或 'conditions.output_transmission'）")
    values: list[Any] = Field(min_length=1, max_length=60, title="离散取值列表")
    label: str | None = Field(default=None, title="图表与表格显示标签（可选）")


class StudyMatrixSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: str = Field(min_length=1, title="要批量扫参的已注册 study 名称（如 'coupled_laser_scan'）")
    base_inputs: dict[str, Any] = Field(default_factory=dict, title="固定基准输入参数")
    axes: list[MatrixAxis] = Field(min_length=1, max_length=2, title="1 或 2 个扫参轴（行=axes[0]，列=axes[1]）")
    metrics: list[str] | None = Field(
        default=None,
        title="要汇总的指标点路径列表（留空自动提取主指标，如 coupled_laser_scan 默认提取 rows.0.output_w 与 rows.0.thermal_focal_mm）",
    )
    title: str | None = Field(default=None, title="汇总标题")
    x_label: str | None = Field(default=None, title="图表横轴显示标签（可选）")
    y_label: str | None = Field(default=None, title="主指标纵轴显示标签（可选）")
    y_labels: dict[str, str] | list[str] | None = Field(
        default=None,
        title="多指标纵轴友好标签映射（支持 {metric_path: label} 字典或按 metrics 顺序的列表）",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_axes_dict(cls, data):
        if isinstance(data, dict) and isinstance(data.get("axes"), dict):
            converted = [{"field": k, "values": v} for k, v in data["axes"].items()]
            data = {**data, "axes": converted}
        return data

    @model_validator(mode="after")
    def check_grid_size(self):
        if self.metrics and len(set(self.metrics)) != len(self.metrics):
            raise ValueError("Metric paths must be unique.")
        paths = []
        total = 1
        for ax in self.axes:
            if not all(part and part.strip() == part for part in ax.field.split(".")):
                raise ValueError(f"Invalid axis path: {ax.field!r}")
            if any((ax.field + ".").startswith(p + ".") or (p + ".").startswith(ax.field + ".") for p in paths):
                raise ValueError("Sweep axes must target distinct, non-overlapping fields.")
            paths.append(ax.field)
            total *= len(ax.values)
        if total > 200:
            raise ValueError(f"参数矩阵总点数 ({total}) 超过上限 200，请缩减网格密度。")
        return self


def _set_nested(mapping: dict, dot_path: str, value: Any) -> None:
    parts = [p for p in str(dot_path).split(".") if p]
    cur = mapping
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def _extract_path(obj: Any, path: str) -> Any:
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, list) and part.isdigit():
            idx = int(part)
            if 0 <= idx < len(cur):
                cur = cur[idx]
            else:
                return None
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _extract_metric(result: dict, path: str) -> Any:
    val = _extract_path(result, path)
    if val is not None:
        return val
    # Ergonomic fallback: on row-based thermal scans, allow shorthand "output_w" -> "rows.0.output_w".
    if "." not in path and isinstance(result.get("rows"), list) and result["rows"]:
        return _extract_path(result["rows"][0], path)
    return None


def _default_metrics_for(method: str, study) -> list[str]:
    if method in {"coupled_laser_scan", "scan_saved_thermal_cavity", "scan_bound_thermal_cavity"}:
        return ["rows.0.output_w", "rows.0.thermal_focal_mm", "rows.0.mode_radius_mm"]
    if study.metrics:
        return list(study.metrics.keys())[:4]
    return ["status"]


def _fmt_cell(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        if not math.isfinite(v):
            return "—"
        return f"{v:.4g}"
    return str(v)


def _format_markdown_table(axes: list[MatrixAxis], matrix: list, metric_label: str) -> str:
    if len(axes) == 1:
        a0 = axes[0]
        header = f"| {a0.label or a0.field} | {metric_label} |"
        sep = "|---|---|"
        lines = [header, sep]
        for xv, mv in zip(a0.values, matrix):
            lines.append(f"| {_fmt_cell(xv)} | {_fmt_cell(mv)} |")
        return "\n".join(lines)
    a0, a1 = axes
    col_headers = [f"{a1.label or a1.field}={_fmt_cell(v)}" for v in a1.values]
    lines = [
        f"| {a0.label or a0.field} \\\\ {a1.label or a1.field} | " + " | ".join(col_headers) + " |",
        "|---|" + "---|" * len(a1.values),
    ]
    for r_val, row in zip(a0.values, matrix):
        lines.append(f"| {_fmt_cell(r_val)} | " + " | ".join(_fmt_cell(v) for v in row) + " |")
    return "\n".join(lines)


_PALETTE_LIGHT = ["#1d4ed8", "#dc2626", "#059669", "#d97706", "#7c3aed", "#0891b2", "#be185d", "#4f46e5"]
_PALETTE_DARK = ["#60a5fa", "#f87171", "#34d399", "#fbbf24", "#c084fc", "#22d3ee", "#f472b6", "#818cf8"]


def _line_points(item):
    # A failed or absent reading breaks the curve, even if both neighbors are valid.
    for x, y in zip(item["x"], item["y"]):
        if all(isinstance(v, (int, float)) and math.isfinite(v) for v in (x, y)):
            yield x, y
        else:
            yield math.nan, math.nan


def _render_matplotlib_lines(
    *,
    series: list[dict],
    scatter: dict | None = None,
    x_label: str = "x",
    y_label: str = "y",
    title: str = "BeamWeft Chart",
    stats_lines: list[str] | None = None,
    theme: str = "light",
) -> tuple[str, bytes] | None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "PingFang SC", "Arial Unicode MS", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
    except Exception:
        return None

    dark = theme == "dark"
    bg = "#0f172a" if dark else "#ffffff"
    fg = "#e2e8f0" if dark else "#0f172a"
    grid_c = "#334155" if dark else "#e2e8f0"
    spine_c = "#475569" if dark else "#cbd5e1"
    palette = _PALETTE_DARK if dark else _PALETTE_LIGHT

    fig, ax = plt.subplots(figsize=(7.6, 4.8), dpi=160)
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)

    for idx, item in enumerate(series):
        pts = list(_line_points(item))
        if not pts:
            continue
        px, py = zip(*pts)
        color = item.get("color") or palette[idx % len(palette)]
        ax.plot(px, py, marker="o", markersize=4.5, linewidth=2.0, label=item.get("label", f"Series {idx + 1}"), color=color)

    if scatter is not None:
        pts = [(x, y) for x, y in zip(scatter["x"], scatter["y"])
               if isinstance(x, (int, float)) and isinstance(y, (int, float)) and math.isfinite(x) and math.isfinite(y)]
        if pts:
            sx, sy = zip(*pts)
            sc_color = "#f97316" if dark else "#dc2626"
            ax.scatter(sx, sy, s=46, zorder=5, color=sc_color, edgecolors=bg, linewidths=0.9, label=scatter.get("label", "Measured"))

    ax.set_title(title, color=fg, fontsize=12.5, fontweight="bold", pad=12)
    ax.set_xlabel(x_label, color=fg, fontsize=10.5)
    ax.set_ylabel(y_label, color=fg, fontsize=10.5)
    ax.grid(True, linestyle="--", alpha=0.55, color=grid_c)
    ax.tick_params(colors=fg, labelsize=9.5)
    for sp in ax.spines.values():
        sp.set_color(spine_c)

    if len(series) + (1 if scatter else 0) > 1:
        leg = ax.legend(frameon=True, facecolor=bg, edgecolor=spine_c, fontsize=9.0, loc="best")
        for text in leg.get_texts():
            text.set_color(fg)

    if stats_lines:
        box_bg = "#1e293b" if dark else "#f8fafc"
        ax.text(
            0.02, 0.97, "\n".join(stats_lines),
            transform=ax.transAxes, va="top", ha="left", fontsize=9.0,
            color=fg, family="monospace",
            bbox=dict(boxstyle="round,pad=0.45", facecolor=box_bg, edgecolor=spine_c, alpha=0.92),
        )

    fig.tight_layout()
    svg_buf = io.StringIO()
    fig.savefig(svg_buf, format="svg", facecolor=bg)
    png_buf = io.BytesIO()
    fig.savefig(png_buf, format="png", facecolor=bg, dpi=160)
    plt.close(fig)
    return svg_buf.getvalue(), png_buf.getvalue()


def _render_matplotlib_multi_panel(
    *,
    panels: list[dict],
    x_label: str = "x",
    title: str = "BeamWeft Parameter Matrix",
    theme: str = "light",
) -> tuple[str, bytes] | None:
    """Render a publication multi-subplot figure when beamweft_matrix sweeps 2+ metrics."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "PingFang SC", "Arial Unicode MS", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
    except Exception:
        return None

    n = len(panels)
    if n == 0:
        return None
    if n == 1:
        p = panels[0]
        return _render_matplotlib_lines(
            series=p["series"],
            x_label=x_label,
            y_label=p["y_label"],
            title=title,
            theme=theme,
        )

    dark = theme == "dark"
    bg = "#0f172a" if dark else "#ffffff"
    fg = "#e2e8f0" if dark else "#0f172a"
    grid_c = "#334155" if dark else "#e2e8f0"
    spine_c = "#475569" if dark else "#cbd5e1"
    palette = _PALETTE_DARK if dark else _PALETTE_LIGHT

    ncols = 2 if n in (2, 4) else (3 if n in (3, 5, 6) else 2)
    nrows = math.ceil(n / ncols)
    fig, axes_grid = plt.subplots(nrows, ncols, figsize=(5.8 * ncols, 4.3 * nrows), dpi=160, squeeze=False)
    fig.patch.set_facecolor(bg)
    flat_axes = [ax for row in axes_grid for ax in row]

    for idx, panel in enumerate(panels):
        ax = flat_axes[idx]
        ax.set_facecolor(bg)
        for s_idx, item in enumerate(panel["series"]):
            pts = list(_line_points(item))
            if not pts:
                continue
            px, py = zip(*pts)
            color = item.get("color") or palette[s_idx % len(palette)]
            ax.plot(px, py, marker="o", markersize=4.2, linewidth=1.9, label=item.get("label", f"Series {s_idx + 1}"), color=color)
        ax.set_title(panel["y_label"], color=fg, fontsize=11.0, fontweight="bold", pad=8)
        ax.set_xlabel(x_label, color=fg, fontsize=9.8)
        ax.set_ylabel(panel["y_label"], color=fg, fontsize=9.8)
        ax.grid(True, linestyle="--", alpha=0.55, color=grid_c)
        ax.tick_params(colors=fg, labelsize=9.0)
        for sp in ax.spines.values():
            sp.set_color(spine_c)
        if len(panel["series"]) > 1:
            leg = ax.legend(frameon=True, facecolor=bg, edgecolor=spine_c, fontsize=8.4, loc="best")
            for text in leg.get_texts():
                text.set_color(fg)

    for extra_ax in flat_axes[n:]:
        extra_ax.set_visible(False)

    fig.suptitle(title, color=fg, fontsize=13.0, fontweight="bold", y=0.99)
    fig.tight_layout(rect=(0.0, 0.0, 1.0, 0.95))
    svg_buf = io.StringIO()
    fig.savefig(svg_buf, format="svg", facecolor=bg)
    png_buf = io.BytesIO()
    fig.savefig(png_buf, format="png", facecolor=bg, dpi=160)
    plt.close(fig)
    return svg_buf.getvalue(), png_buf.getvalue()


def _fallback_svg_lines(series, scatter, x_label, y_label, title, stats_lines, theme):
    dark = theme == "dark"
    bg = "#0f172a" if dark else "#ffffff"
    fg = "#e2e8f0" if dark else "#0f172a"
    grid = "#334155" if dark else "#e2e8f0"
    palette = _PALETTE_DARK if dark else _PALETTE_LIGHT
    all_x, all_y = [], []
    for s in series:
        for x, y in zip(s["x"], s["y"]):
            if isinstance(x, (int, float)) and isinstance(y, (int, float)) and math.isfinite(x) and math.isfinite(y):
                all_x.append(float(x))
                all_y.append(float(y))
    if scatter:
        for x, y in zip(scatter["x"], scatter["y"]):
            if isinstance(x, (int, float)) and isinstance(y, (int, float)) and math.isfinite(x) and math.isfinite(y):
                all_x.append(float(x))
                all_y.append(float(y))
    if not all_x:
        return None
    xmin, xmax = min(all_x), max(all_x)
    ymin, ymax = min(all_y), max(all_y)
    if xmax == xmin:
        xmax += 1.0
    if ymax == ymin:
        ymax += 1.0
    W, H = 760, 460
    ml, mr, mt, mb = 72, 30, 52, 58
    pw, ph = W - ml - mr, H - mt - mb

    def sx(x):
        return ml + (x - xmin) / (xmax - xmin) * pw

    def sy(y):
        return mt + ph - (y - ymin) / (ymax - ymin) * ph

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
             f'<rect width="{W}" height="{H}" fill="{bg}"/>',
             f'<text x="{W/2}" y="28" text-anchor="middle" fill="{fg}" font-family="sans-serif" font-size="15" font-weight="bold">{html.escape(title)}</text>',
             f'<rect x="{ml}" y="{mt}" width="{pw}" height="{ph}" fill="none" stroke="{grid}"/>']
    for idx, s in enumerate(series):
        col = palette[idx % len(palette)]
        path = []
        move = True
        for x, y in _line_points(s):
            if not math.isfinite(x):
                move = True
                continue
            path.append(f"{'M' if move else 'L'}{sx(x):.1f},{sy(y):.1f}")
            parts.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="2.5" fill="{col}"/>')
            move = False
        if path:
            d = " ".join(path)
            parts.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2.2"/>')
    if scatter:
        for x, y in zip(scatter["x"], scatter["y"]):
            if isinstance(x, (int, float)) and isinstance(y, (int, float)) and math.isfinite(x) and math.isfinite(y):
                parts.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="4.2" fill="#dc2626"/>')
    parts.append(f'<text x="{ml+pw/2}" y="{H-14}" text-anchor="middle" fill="{fg}" font-family="sans-serif" font-size="12">{html.escape(x_label)}</text>')
    parts.append(f'<text x="18" y="{mt+ph/2}" text-anchor="middle" fill="{fg}" font-family="sans-serif" font-size="12" transform="rotate(-90 18 {mt+ph/2})">{html.escape(y_label)}</text>')
    if stats_lines:
        for i, line in enumerate(stats_lines):
            parts.append(f'<text x="{ml+12}" y="{mt+20+16*i}" fill="{fg}" font-family="monospace" font-size="11">{html.escape(line)}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def execute_matrix(
    *,
    method: str,
    base_inputs: dict,
    axes: list[dict] | dict,
    metrics: list[str] | None = None,
    title: str | None = None,
    x_label: str | None = None,
    y_label: str | None = None,
    y_labels: dict[str, str] | list[str] | None = None,
    output: str | Path | None = None,
    theme: str = "light",
    study_registry_fn,
    run_root_fn,
    json_clean_fn,
    save_json_fn,
    toolkit_version: str,
    engine_version: str,
) -> dict:
    """Run a 1D or 2D parameter sweep over any registered deterministic BeamWeft study."""
    try:
        spec = StudyMatrixSpec.model_validate({
            "method": method,
            "base_inputs": base_inputs,
            "axes": axes,
            "metrics": metrics,
            "title": title,
            "x_label": x_label,
            "y_label": y_label,
            "y_labels": y_labels,
        })
    except ValidationError as exc:
        raise format_validation_error(exc, StudyMatrixSpec, "study_matrix", minimal_example_for("study_matrix")) from None

    reg = study_registry_fn()
    if spec.method not in reg:
        close = suggest_close_names(spec.method, sorted(reg), limit=8)
        raise ValueError(f"Unknown study method '{spec.method}'. Close matches: {close}")
    study, _provider = reg[spec.method]
    metric_paths = list(spec.metrics) if spec.metrics else _default_metrics_for(spec.method, study)

    # Validate first grid point early with self-healing error formatting.
    first_payload = copy.deepcopy(spec.base_inputs)
    for ax in spec.axes:
        _set_nested(first_payload, ax.field, ax.values[0])
    try:
        study.inputs.model_validate(first_payload)
    except ValidationError as exc:
        raise format_validation_error(exc, study.inputs, spec.method, minimal_example_for(spec.method, study.inputs)) from None
    rows_summary = []
    warnings = {}

    def eval_point(overrides: dict[str, Any]) -> dict[str, Any]:
        payload = copy.deepcopy(spec.base_inputs)
        for field_path, val in overrides.items():
            _set_nested(payload, field_path, val)
        row = {"coords": overrides}
        point_warnings = check_unit_warnings(payload)
        try:
            from app.workbench.studies import compute_study
            res = compute_study(study, _provider, study.inputs.model_validate(payload))
            values = {m: _extract_metric(res, m) for m in metric_paths}
            row["status"] = res.get("status", "completed")
            point_warnings.extend(res.get("warnings") or ())
            for key in ("resolved_material", "temperature_evidence"):
                if res.get(key):
                    row[key] = res[key]
            missing = [m for m, value in values.items() if value is None]
            if missing and row["status"] in ("completed", "ok", "good"):
                row["status"] = "partial"
                point_warnings.append("Unavailable metrics: " + ", ".join(missing))
        except Exception as exc:
            row.update(status="error", error=str(exc))
            point_warnings.append(f"Failed to compute {', '.join(metric_paths)} at {overrides}: {exc}")
            values = {m: None for m in metric_paths}
        if point_warnings:
            row["warnings"] = point_warnings
            for warning in point_warnings:
                warnings.setdefault(str(warning), None)
        rows_summary.append({**row, "metrics": values})
        return values

    if len(spec.axes) == 1:
        a0 = spec.axes[0]
        matrices = {m: [] for m in metric_paths}
        for v0 in a0.values:
            vals = eval_point({a0.field: v0})
            for m in metric_paths:
                matrices[m].append(vals[m])
    else:
        a0, a1 = spec.axes
        matrices = {m: [] for m in metric_paths}
        for v0 in a0.values:
            row_map = {m: [] for m in metric_paths}
            for v1 in a1.values:
                vals = eval_point({a0.field: v0, a1.field: v1})
                for m in metric_paths:
                    row_map[m].append(vals[m])
            for m in metric_paths:
                matrices[m].append(row_map[m])

    # Resolve friendly display labels for every metric and axis.
    def resolve_metric_label(idx: int, m: str) -> str:
        if isinstance(spec.y_labels, dict) and m in spec.y_labels and spec.y_labels[m]:
            return str(spec.y_labels[m])
        if isinstance(spec.y_labels, list) and idx < len(spec.y_labels) and spec.y_labels[idx]:
            return str(spec.y_labels[idx])
        if idx == 0 and spec.y_label:
            return str(spec.y_label)
        return _pretty_metric_label(m, study=study)

    metric_labels = {m: resolve_metric_label(i, m) for i, m in enumerate(metric_paths)}
    markdown_tables = {m: _format_markdown_table(spec.axes, matrices[m], metric_labels[m]) for m in metric_paths}

    # Build plottable panels for ALL numeric metrics (not just metrics[0]).
    primary_metric = metric_paths[0]
    if len(spec.axes) == 1:
        a0 = spec.axes[0]
        x_lbl = spec.x_label or a0.label or _pretty_metric_label(a0.field)
        x_numeric = all(isinstance(v, (int, float)) for v in a0.values)
    else:
        a0, a1 = spec.axes
        x_lbl = spec.x_label or a1.label or _pretty_metric_label(a1.field)
        x_numeric = all(isinstance(v, (int, float)) for v in a1.values)

    panels = []
    if x_numeric:
        for m in metric_paths:
            m_lbl = metric_labels[m]
            m_series = []
            if len(spec.axes) == 1:
                a0 = spec.axes[0]
                if any(isinstance(v, (int, float)) and math.isfinite(v) for v in matrices[m]):
                    m_series.append({"label": m_lbl, "x": a0.values, "y": matrices[m]})
            else:
                a0, a1 = spec.axes
                row_lbl = a0.label or _pretty_metric_label(a0.field)
                for v0, row_vals in zip(a0.values, matrices[m]):
                    if any(isinstance(v, (int, float)) and math.isfinite(v) for v in row_vals):
                        m_series.append({"label": f"{row_lbl}={_fmt_cell(v0)}", "x": a1.values, "y": row_vals})
            if m_series:
                panels.append({"metric": m, "y_label": m_lbl, "series": m_series})

    chart_title = spec.title or (
        f"{study.title} — {metric_labels[primary_metric]}" if len(panels) <= 1 else f"{study.title} Parameter Matrix"
    )

    extrapolated = any(row.get("temperature_evidence", {}).get("warnings") for row in rows_summary)
    if extrapolated:
        chart_title += " (includes temperature extrapolation)"

    root = run_root_fn(output)
    run_id = uuid4().hex
    destination = root / f"matrix-{spec.method}-{run_id}"
    with TemporaryDirectory(dir=root, prefix=".beamweft-") as stage:
        dest = Path(stage) / "run"
        dest.mkdir()
        artifacts: dict[str, str] = {}

        if panels:
            combined = _render_matplotlib_multi_panel(
                panels=panels, x_label=x_lbl, title=chart_title, theme=theme
            )
            if combined:
                svg_txt, png_bytes = combined
                (dest / "matrix_chart.svg").write_text(svg_txt, encoding="utf-8")
                (dest / "matrix_chart.png").write_bytes(png_bytes)
                artifacts["chart_svg"] = str(dest / "matrix_chart.svg")
                artifacts["chart_png"] = str(dest / "matrix_chart.png")
            else:
                svg_txt = _fallback_svg_lines(panels[0]["series"], None, x_lbl, panels[0]["y_label"], chart_title, None, theme)
                if svg_txt:
                    (dest / "matrix_chart.svg").write_text(svg_txt, encoding="utf-8")
                    artifacts["chart_svg"] = str(dest / "matrix_chart.svg")

            # When 2+ metrics are plotted, also export clean individual per-metric figures.
            if len(panels) > 1:
                for idx, panel in enumerate(panels):
                    slug = _slugify(panel["metric"].split(".")[-1])
                    single_title = f"{spec.title or study.title} — {panel['y_label']}"
                    if extrapolated:
                        single_title += " (includes temperature extrapolation)"
                    single = _render_matplotlib_lines(
                        series=panel["series"], x_label=x_lbl, y_label=panel["y_label"], title=single_title, theme=theme
                    )
                    if single:
                        s_svg, s_png = single
                        f_svg = dest / f"matrix_chart_{idx}_{slug}.svg"
                        f_png = dest / f"matrix_chart_{idx}_{slug}.png"
                        f_svg.write_text(s_svg, encoding="utf-8")
                        f_png.write_bytes(s_png)
                        artifacts[f"chart_{idx}_svg"] = str(f_svg)
                        artifacts[f"chart_{idx}_png"] = str(f_png)

        md_sections = [
            f"## {metric_labels[m]} (`{m}`)\n\n{tbl}" for m, tbl in markdown_tables.items()
        ]
        md_doc = f"# {chart_title}\n\n" + "\n\n".join(md_sections) + "\n"
        if warnings:
            md_doc += "\n## Warnings\n\n" + "".join(f"- {message}\n" for message in warnings)
        (dest / "summary.md").write_text(md_doc, encoding="utf-8")
        artifacts["summary_md"] = str(dest / "summary.md")

        completed_count = sum(1 for r in rows_summary if r["status"] in ("completed", "ok", "good"))
        payload_out = {
            "run_id": run_id,
            "toolkit_version": toolkit_version,
            "engine_version": engine_version,
            "method": spec.method,
            "title": chart_title,
            "status": "completed" if completed_count == len(rows_summary) else ("partial" if any(r["status"] in ("partial", "completed", "ok", "good") for r in rows_summary) else "failed"),
            "total_points": len(rows_summary),
            "completed_points": completed_count,
            "axes": [{"field": ax.field, "label": ax.label or _pretty_metric_label(ax.field), "values": ax.values} for ax in spec.axes],
            "metrics": metric_paths,
            "metric_labels": metric_labels,
            "matrices": matrices,
            "markdown_tables": markdown_tables,
            **({"warnings": list(warnings)} if warnings else {}),
            "artifacts": {**artifacts, "matrix_json": str(dest / "matrix.json")},
        }
        payload_out["artifacts"] = {key: str(destination / Path(value).name)
                                    for key, value in payload_out["artifacts"].items()}
        save_json_fn({**payload_out, "base_inputs": spec.base_inputs, "rows": rows_summary}, dest / "matrix.json")
        dest.rename(destination)
    return json_clean_fn(payload_out)


# ---------------------------------------------------------------------------
# Wave 3.2: Multi-curve simulation vs measured CSV overlay + RMSE / R² / ratio
# ---------------------------------------------------------------------------

def _overlay_axis(path, values):
    """Convert each simulated axis to the same units as the measurement reader."""
    stem, sep, suffix = path.rpartition("_")
    if not sep:
        return values, _pretty_metric_label(path), None
    if suffix in LENGTH_TO_MM:
        scale, unit = LENGTH_TO_MM[suffix], "mm"
    elif suffix in POWER_SCALE or suffix in {"w", "mw", "uw", "kw"}:
        scale, unit = POWER_SCALE[suffix[:-1] + "W"], "W"
    else:
        return values, _pretty_metric_label(path), None
    leaf = stem.split(".")[-1]
    # Older checkout engines predate automatic diameter ingestion.
    diameter = getattr(measurement_data, "DIAMETER_HEADER", None)
    if unit == "mm" and diameter and diameter.search(leaf):
        scale *= 0.5
        stem = diameter.sub("radius", leaf)
    scaled = [v * scale if type(v) in (int, float) else None for v in values]
    return scaled, _pretty_metric_label(f"{stem}_{unit.lower()}"), unit


def _extract_xy_from_run(source_path: Path, sim_x: str | None = None, sim_y: str | None = None):
    """Return values, title, axis labels and canonical units for one overlay."""
    src = resolve_run_source(source_path)
    res_file = (src / "result.json") if src.is_dir() else src
    if not res_file.is_file():
        raise ValueError(f"Could not find result.json in {src}")
    data = parse_input_json(res_file.read_text(encoding="utf-8-sig"))
    method = ((data.get("study_record") or {}).get("name")) or data.get("method") or ""

    def extract_series(path_expr: str) -> list[Any]:
        expr = str(path_expr).strip()
        parts = expr.split(".")
        if "*" in parts:
            star_i = parts.index("*")
            arr = _extract_path(data, ".".join(parts[:star_i]))
            tail = ".".join(parts[star_i + 1:])
            if not isinstance(arr, list):
                return []
            return [_extract_path(item, tail) if tail else item for item in arr]
        val = _extract_path(data, expr)
        if isinstance(val, list):
            return val
        # Ergonomic shorthand fallback: allow sim_x='pump_w', sim_y='output_w' (or 'probes.0.peak_irradiance_two_way_kw_cm2')
        # directly on coupled_laser_scan / row-based results and on standard container dicts.
        if isinstance(data.get("rows"), list) and data["rows"]:
            row_vals = [_extract_path(row, expr) for row in data["rows"]]
            if any(v is not None for v in row_vals):
                return row_vals
        for container_key in ("power_curve", "data", "profile", "waveform", "pulse_waveform"):
            sub = data.get(container_key)
            if isinstance(sub, dict):
                sub_val = _extract_path(sub, expr)
                if isinstance(sub_val, list):
                    return sub_val
        return []

    if bool(sim_x) != bool(sim_y):
        raise ValueError("Provide both sim_x and sim_y, or omit both for automatic detection.")
    if sim_x and sim_y:
        xs, xl, xu = _overlay_axis(sim_x, extract_series(sim_x))
        ys, yl, yu = _overlay_axis(sim_y, extract_series(sim_y))
        return xs, ys, f"Model ({method})" if method else src.stem, xl, yl, (xu, yu)

    if isinstance(data.get("rows"), list) and data["rows"] and "pump_w" in data["rows"][0] and "output_w" in data["rows"][0]:
        xs = [r.get("pump_w") for r in data["rows"]]
        ys = [r.get("output_w") for r in data["rows"]]
        return xs, ys, f"Model ({method or 'thermal cavity'})", "Pump Power (W)", "Output Power (W)", ("W", "W")
    if isinstance(data.get("power_curve"), dict):
        pc = data["power_curve"]
        return list(pc["pump_w"]), list(pc["output_w"]), "Model (CW saturated)", "Pump Power (W)", "Output Power (W)", ("W", "W")
    if isinstance(data.get("data"), dict) and "pump_w" in data["data"] and "output_w" in data["data"]:
        d = data["data"]
        if "fit_pump_w" in d and "fit_output_w" in d:
            return list(d["fit_pump_w"]), list(d["fit_output_w"]), "Fitted Power Curve", "Pump Power (W)", "Output Power (W)", ("W", "W")
        return list(d["pump_w"]), list(d["output_w"]), "Power Curve", "Pump Power (W)", "Output Power (W)", ("W", "W")
    if isinstance(data.get("data"), dict) and "curve_z_mm" in data["data"] and "curve_radius_mm" in data["data"]:
        d = data["data"]
        return list(d["curve_z_mm"]), list(d["curve_radius_mm"]), "Fitted Caustic", "z (mm)", "Radius (mm)", ("mm", "mm")
    if isinstance(data.get("profile"), dict) and "z_mm" in data["profile"] and ("w_um" in data["profile"] or "w_mm" in data["profile"]):
        p = data["profile"]
        key = "w_mm" if "w_mm" in p else "w_um"
        ys, _, _ = _overlay_axis(key, p[key])
        return list(p["z_mm"]), ys, "Pump Profile", "z (mm)", "Radius (mm)", ("mm", "mm")
    raise ValueError(
        f"Cannot auto-detect x/y curve from {res_file} (method={method!r}). Pass sim_x and sim_y explicitly (e.g. sim_x='pump_w', sim_y='output_w')."
    )


def _interp_y(xs: list[float], ys: list[float], target_x: float) -> float:
    pairs = sorted((float(x), float(y)) for x, y in zip(xs, ys)
                   if isinstance(x, (int, float)) and isinstance(y, (int, float)) and math.isfinite(x) and math.isfinite(y))
    if not pairs:
        raise ValueError("Simulation curve has no finite points.")
    for x, y in pairs:
        if x == target_x:
            return y
    for x, y in (pairs[0], pairs[-1]):
        if abs(x - target_x) <= 4 * max(math.ulp(x), math.ulp(target_x)):
            return y
    if target_x < pairs[0][0] or target_x > pairs[-1][0]:
        raise ValueError(
            f"Measured x={target_x:g} lies outside simulated range [{pairs[0][0]:g}, {pairs[-1][0]:g}]. "
            "Include all measured x points inside the simulation sweep range."
        )
    for (x0, y0), (x1, y1) in zip(pairs, pairs[1:]):
        if x0 <= target_x <= x1:
            t = (target_x - x0) / (x1 - x0) if x1 != x0 else 0.0
            return y0 + t * (y1 - y0)
    return pairs[-1][1]


def render_overlay_figure(
    *,
    source: str | Path,
    measured_csv: str | Path | None = None,
    extra_sources: list[str] | None = None,
    labels: list[str] | None = None,
    x_column: str | None = None,
    y_column: str | None = None,
    x_unit: str | None = None,
    y_unit: str | None = None,
    sim_x: str | None = None,
    sim_y: str | None = None,
    theme: str = "light",
    title: str | None = None,
    output: str | Path | None = None,
) -> dict:
    """Overlay one or more simulation curves with optional measured CSV scatter + RMSE / R² / mean_ratio."""
    src_path = resolve_run_source(source)
    all_sources = [src_path, *(resolve_run_source(p) for p in (extra_sources or ()))]
    series = []
    for idx, sp in enumerate(all_sources):
        xs, ys, auto_lbl, xl, yl, units = _extract_xy_from_run(sp, sim_x=sim_x, sim_y=sim_y)
        if not xs or len(xs) != len(ys):
            raise ValueError(f"Expected non-empty paired simulation arrays in {sp}, got {len(xs)} x and {len(ys)} y.")
        if idx == 0:
            x_label, y_label, axes = xl, yl, units
        elif units != axes:
            raise ValueError(f"Cannot overlay incompatible axes {axes} and {units} in {sp}.")
        if measured_csv is not None and idx == 0:
            if None in axes:
                raise ValueError("Measured overlays require simulation paths with power or length units (e.g. pump_w, w_um).")
            samples = {}
            for x, y in zip(xs, ys):
                if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y)):
                    raise ValueError("Incomplete simulation curve: cannot interpolate across missing or non-finite samples.")
                if x in samples and samples[x] != y:
                    raise ValueError(f"Conflicting simulation values at x={x}. Select a single sweep branch.")
                samples[x] = y
        lbl = labels[idx] if (labels and idx < len(labels) and labels[idx]) else auto_lbl
        series.append({"label": lbl, "x": xs, "y": ys})

    scatter = None
    comparison = None
    csv_meta = None
    stats_lines = []
    if measured_csv is not None:
        csv_path = Path(measured_csv).expanduser().resolve()
        if not csv_path.is_file():
            raise ValueError(f"Measured CSV file not found: {csv_path}")
        role = "caustic" if axes[1] == "mm" else "power"
        if axes[0] != axes[1] and not (x_column and y_column):
            raise ValueError("Mixed-axis overlays require explicit x_column and y_column.")
        mx, my, csv_meta = read_named_csv_columns(
            csv_path,
            x_column=x_column,
            y_column=y_column,
            x_unit=x_unit,
            y_unit=y_unit,
            x_kind="power" if axes[0] == "W" else "length",
            y_kind="power" if axes[1] == "W" else "length",
            role=role,
        )
        # The shared CSV reader normalizes dependent caustic widths only.
        # Mirror the simulation's diameter -> radius convention on x as well.
        if axes[0] == "mm" and measurement_data.DIAMETER_HEADER.search(csv_meta["x_column"]):
            mx = [x / 2 for x in mx]
            csv_meta["x_scale_to_canonical"] /= 2
            csv_meta["x_width_kind"] = "diameter (divided by 2 to radius)"
        if role == "caustic" and "width_kind" not in csv_meta:
            raise ValueError("This engine cannot distinguish diameter from radius in CSV overlays. Update the engine.")
        scatter = {"label": f"Measured ({csv_path.name})", "x": mx, "y": my}
        primary = series[0]
        points = []
        sq_errs = []
        abs_errs = []
        ratios = []
        for x_val, y_meas in zip(mx, my):
            y_mod = _interp_y(primary["x"], primary["y"], x_val)
            err = y_meas - y_mod
            sq_errs.append(err * err)
            abs_errs.append(abs(err))
            ratio = (y_meas / y_mod) if y_mod > 0 else None
            if ratio is not None:
                ratios.append(ratio)
            points.append({
                "x": x_val,
                "model_y": y_mod,
                "measured_y": y_meas,
                "residual": err,
                "ratio": ratio,
            })
        rmse = math.sqrt(sum(sq_errs) / len(sq_errs))
        mae = sum(abs_errs) / len(abs_errs)
        y_mean = sum(my) / len(my)
        ss_tot = sum((y - y_mean) ** 2 for y in my)
        r_squared = (1.0 - sum(sq_errs) / ss_tot) if ss_tot > 0 else None
        mean_ratio = (sum(ratios) / len(ratios)) if ratios else None
        comparison = {
            "x_unit": axes[0],
            "y_unit": axes[1],
            "n_points": len(points),
            "rmse": rmse,
            "mae": mae,
            "max_abs_error": max(abs_errs),
            "r_squared": r_squared,
            "mean_ratio": mean_ratio,
            "points": points,
        }
        unit_tag = f" {axes[1]}"
        stats_lines = [f"N = {len(points)} pts", f"RMSE = {rmse:.4g}{unit_tag}"]
        if r_squared is not None:
            stats_lines.append(f"R² = {r_squared:.5f}")
        if mean_ratio is not None:
            stats_lines.append(f"Meas/Model = {mean_ratio:.4f}")

    base_dir = src_path if src_path.is_dir() else src_path.parent
    out_dir = Path(output).expanduser().resolve() if output else (base_dir / f"overlay-{theme}")
    out_dir.mkdir(parents=True, exist_ok=True)
    fig_title = title or ("Simulation vs Measured Comparison" if measured_csv else "Multi-Curve Comparison")

    artifacts = {}
    rendered = _render_matplotlib_lines(
        series=series, scatter=scatter, x_label=x_label, y_label=y_label,
        title=fig_title, stats_lines=stats_lines, theme=theme,
    )
    if rendered:
        svg_txt, png_bytes = rendered
        (out_dir / "overlay.svg").write_text(svg_txt, encoding="utf-8")
        (out_dir / "overlay.png").write_bytes(png_bytes)
        artifacts["overlay_svg"] = str(out_dir / "overlay.svg")
        artifacts["overlay_png"] = str(out_dir / "overlay.png")
    else:
        svg_txt = _fallback_svg_lines(series, scatter, x_label, y_label, fig_title, stats_lines, theme)
        if svg_txt:
            (out_dir / "overlay.svg").write_text(svg_txt, encoding="utf-8")
            artifacts["overlay_svg"] = str(out_dir / "overlay.svg")

    out = {
        "source": str(src_path),
        "kind": "overlay",
        "theme": theme,
        "title": fig_title,
        "artifacts": artifacts,
    }
    if comparison is not None:
        out["comparison"] = comparison
    if csv_meta is not None:
        out["csv_ingestion"] = csv_meta
        if csv_meta.get("warnings"):
            out["warnings"] = csv_meta["warnings"]
    return out
