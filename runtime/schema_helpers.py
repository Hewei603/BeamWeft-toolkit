"""Compact schema views, verified minimal examples, and self-healing validation errors."""
from __future__ import annotations

import copy
import difflib
import json
import math
import types
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError
from pydantic_core import PydanticUndefined


def unique_fields(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate input field: {key!r}")
        obj[key] = value
    return obj


def parse_input_json(text):
    """Reject silently overwritten fields and numbers outside binary64 range."""
    def number(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError(f"Non-finite input: {token}")
        return value

    return json.loads(text, object_pairs_hook=unique_fields, parse_float=number, parse_constant=number)


# Fields that accept a 0-1 fraction (NOT percentage).
FRACTION_FIELDS = frozenset({
    "output_transmission",
    "output_coupler_transmission",
    "roundtrip_passive_loss",
    "absorption_fraction",
    "pump_yield",
    "pump_mode_fraction",
    "q_open_loss",
    "q_closed_loss",
    "fluorescence_escape_fraction",
    "initial_transmission",
    "maximum_transmission",
    "lower_level_thermal_fraction",
    "spectral_transmission",
    "spontaneous_beta",
})

# Length fields in mm where an abnormally large number almost certainly means µm was entered.
SUSPECT_UM_MM_THRESHOLDS: dict[str, tuple[float, str]] = {
    "pump_radius_mm": (20.0, "mm (e.g. 0.3 mm = 300 µm)"),
    "rod_radius_mm": (50.0, "mm (e.g. 1.5 mm = 1500 µm)"),
    "probe_radius_mm": (50.0, "mm (e.g. 0.3 mm = 300 µm)"),
    "input_radius_mm": (50.0, "mm (e.g. 0.5 mm = 500 µm)"),
    "waist_radius_mm": (50.0, "mm (e.g. 0.2 mm = 200 µm)"),
}

# Huge recursive sub-models that should be summarized by reference in compact view.
LARGE_MODEL_HINTS: dict[str, str] = {
    "OpticalLayout": "object (see beamweft_schema('optical_project') -> system/observation_planes/incident_paths)",
    "LayoutSystem": "object (see beamweft_schema('optical_project') -> system)",
    "PortNetwork": "object (see beamweft_schema('solve_port_network'))",
    "CoherentField": "object (state output from propagate_coherent_field)",
    "RayBundle": "object (state output from sample_phase_space_source / assemble_ray_bundle)",
    "PowerWaveform": "object ({time_ns: [...], channels: [{uid, wavelength_nm, power_w: [...]}]})",
    "IntensityMap": "object ({x_edges_mm, y_edges_mm, values, signal_unit, x_label, y_label})",
}


def _short_type(annotation: Any) -> str:
    if annotation is None or annotation is type(None):
        return "null"
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is Literal:
        return " | ".join(json.dumps(v, ensure_ascii=False) for v in args)
    if origin in (Union, types.UnionType):
        parts = [_short_type(a) for a in args if a is not type(None)]
        nullable = any(a is type(None) for a in args)
        joined = " | ".join(dict.fromkeys(parts))
        return f"{joined} | null" if nullable else joined
    if origin in (list, tuple, set):
        inner = ", ".join(_short_type(a) for a in args) if args else "any"
        return f"{origin.__name__}[{inner}]"
    if origin is dict:
        if len(args) == 2:
            return f"dict[{_short_type(args[0])}, {_short_type(args[1])}]"
        return "dict"
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation.__name__
    if hasattr(annotation, "__name__"):
        return annotation.__name__
    text = str(annotation)
    return text.replace("typing.", "")


def _extract_bounds(field_info) -> str | None:
    parts = []
    for meta in getattr(field_info, "metadata", ()) or ():
        for attr, sym in (("gt", ">"), ("ge", ">="), ("lt", "<"), ("le", "<="),
                          ("min_length", "min_len="), ("max_length", "max_len=")):
            val = getattr(meta, attr, None)
            if val is not None:
                parts.append(f"{sym}{val}")
    return ", ".join(parts) if parts else None


def _unwrap_model_class(annotation: Any) -> type[BaseModel] | None:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        for arg in get_args(annotation):
            if isinstance(arg, type) and issubclass(arg, BaseModel):
                return arg
    return None


def _default_preview(field_info) -> Any:
    if field_info.is_required():
        return PydanticUndefined
    if field_info.default is not PydanticUndefined:
        val = field_info.default
        if isinstance(val, BaseModel):
            return "<default object>"
        return val
    if field_info.default_factory is not None:
        try:
            val = field_info.default_factory()
            if isinstance(val, BaseModel):
                return "<default object>"
            if isinstance(val, (list, dict)) and len(val) > 6:
                return f"<{type(val).__name__} len={len(val)}>"
            return val
        except Exception:
            return "<factory>"
    return None


def compact_model_fields(model_cls: type[BaseModel], *, max_depth: int = 1, _depth: int = 0) -> list[dict]:
    """Build a compact, token-efficient field summary for a Pydantic model."""
    rows: list[dict] = []
    for name, finfo in model_cls.model_fields.items():
        type_str = _short_type(finfo.annotation)
        entry: dict[str, Any] = {
            "name": name,
            "type": type_str,
            "required": finfo.is_required(),
        }
        default = _default_preview(finfo)
        if default is not PydanticUndefined:
            entry["default"] = default
        bounds = _extract_bounds(finfo)
        if bounds:
            entry["bounds"] = bounds
        if finfo.title:
            entry["title"] = finfo.title
        elif finfo.description:
            entry["title"] = finfo.description[:120]
        sub_cls = _unwrap_model_class(finfo.annotation)
        if sub_cls is not None:
            if sub_cls.__name__ in LARGE_MODEL_HINTS:
                entry["hint"] = LARGE_MODEL_HINTS[sub_cls.__name__]
            elif _depth < max_depth and len(sub_cls.model_fields) <= 50:
                entry["nested_fields"] = compact_model_fields(sub_cls, max_depth=max_depth, _depth=_depth + 1)
        rows.append(entry)
    return rows


def suggest_close_names(query: str, candidates: list[str] | tuple[str, ...], limit: int = 6) -> list[str]:
    """Rank closest valid names using difflib + substring + token overlap."""
    q = str(query).strip()
    if not q:
        return list(candidates)[:limit]
    ql = q.casefold()
    q_tokens = {tok for tok in ql.replace("-", "_").split("_") if tok}
    scored: dict[str, float] = {}
    for cand in candidates:
        cl = cand.casefold()
        score = difflib.SequenceMatcher(None, ql, cl).ratio()
        if ql in cl or cl in ql:
            score += 0.35
        c_tokens = {tok for tok in cl.replace("-", "_").split("_") if tok}
        if q_tokens and c_tokens:
            overlap = len(q_tokens & c_tokens) / max(len(q_tokens), len(c_tokens))
            score += 0.45 * overlap
        if score >= 0.42:
            scored[cand] = score
    ranked = sorted(scored, key=lambda k: (-scored[k], k))
    return ranked[:limit]


def _resolve_submodel(model_cls: type[BaseModel], loc: tuple[Any, ...]) -> type[BaseModel] | None:
    cur: Any = model_cls
    for part in loc:
        if isinstance(part, int):
            if get_origin(cur) in (list, tuple):
                args = get_args(cur)
                cur = args[0] if args else None
            continue
        if isinstance(cur, type) and issubclass(cur, BaseModel):
            finfo = cur.model_fields.get(str(part))
            if finfo is None:
                return cur
            sub = _unwrap_model_class(finfo.annotation)
            if sub is not None:
                cur = sub
            else:
                cur = finfo.annotation
        else:
            return None
    return cur if isinstance(cur, type) and issubclass(cur, BaseModel) else None


def _field_hint(model_cls: type[BaseModel], field_name: str) -> str:
    finfo = model_cls.model_fields.get(field_name)
    if finfo is None:
        return field_name
    parts = [_short_type(finfo.annotation)]
    bounds = _extract_bounds(finfo)
    if bounds:
        parts.append(bounds)
    if finfo.title:
        parts.append(finfo.title)
    default = _default_preview(finfo)
    if default is not PydanticUndefined:
        parts.append(f"default={default!r}")
    return f"{field_name} ({'; '.join(parts)})"


def format_validation_error(
    exc: ValidationError,
    model_cls: type[BaseModel],
    target_name: str,
    minimal_example: dict | None = None,
) -> ValueError:
    """Turn a Pydantic ValidationError into a self-healing error with close field matches, units, and minimal example."""
    lines = [f"Input validation failed for '{target_name}':"]
    for err in exc.errors()[:12]:
        loc = tuple(err.get("loc", ()))
        path = ".".join(str(x) for x in loc) or "<root>"
        etype = err.get("type", "")
        msg = err.get("msg", "")
        inp = err.get("input")
        parent_model = _resolve_submodel(model_cls, loc[:-1]) if loc else model_cls
        leaf = str(loc[-1]) if loc else ""

        if etype == "extra_forbidden" and parent_model is not None:
            valid_names = list(parent_model.model_fields.keys())
            matches = suggest_close_names(leaf, valid_names, limit=3)
            if matches:
                suggestions = ", ".join(_field_hint(parent_model, m) for m in matches)
                lines.append(f"  - Unknown field '{path}'. Did you mean: {suggestions}?")
            else:
                lines.append(f"  - Unknown field '{path}'. Valid fields: {', '.join(valid_names[:15])}.")
        elif etype == "missing":
            hint = _field_hint(parent_model, leaf) if parent_model is not None and leaf in parent_model.model_fields else path
            lines.append(f"  - Missing required field '{path}': expected {hint}.")
        elif etype in {"less_than", "less_than_equal"} and leaf in FRACTION_FIELDS and isinstance(inp, (int, float)) and inp >= 1:
            lines.append(
                f"  - Unit error on '{path}' (got {inp!r}): expects a 0-1 fraction (e.g. 0.10 for 10%), NOT a percentage."
            )
        else:
            detail = f" (got {inp!r})" if isinstance(inp, (int, float, str, bool)) else ""
            if parent_model is not None and leaf in parent_model.model_fields:
                lines.append(f"  - Invalid '{path}'{detail}: {msg}. Expected {_field_hint(parent_model, leaf)}.")
            else:
                lines.append(f"  - Invalid '{path}'{detail}: {msg}.")

    if len(exc.errors()) > 12:
        lines.append(f"  ... and {len(exc.errors()) - 12} more validation error(s).")

    if minimal_example is not None:
        snippet = json.dumps(minimal_example, ensure_ascii=False)
        if len(snippet) > 1200:
            snippet = snippet[:1180] + " ... }"
        lines.append(f"Minimal runnable example for '{target_name}': {snippet}")
    lines.append(f"Tip: call beamweft_schema('{target_name}') for compact field names, units and defaults.")
    return ValueError("\n".join(lines))


def check_unit_warnings(data: Any, *, prefix: str = "") -> list[str]:
    """Non-blocking sanity warnings for obvious µm-in-mm unit slips without blocking edge cases."""
    warnings: list[str] = []
    if isinstance(data, dict):
        for key, value in data.items():
            full = f"{prefix}.{key}" if prefix else key
            if key in SUSPECT_UM_MM_THRESHOLDS and isinstance(value, (int, float)) and math.isfinite(value):
                threshold, unit_note = SUSPECT_UM_MM_THRESHOLDS[key]
                if value >= threshold:
                    warnings.append(
                        f"Unit warning: '{full}' = {value:g} is unusually large; this field uses {unit_note}, not µm."
                    )
            elif isinstance(value, dict):
                warnings.extend(check_unit_warnings(value, prefix=full))
    return warnings


# ---------------------------------------------------------------------------
# Canonical reusable building blocks for verified minimal_examples
# ---------------------------------------------------------------------------

_SIMPLE_CAVITY_SYSTEM = {
    "mode": "standing_wave",
    "wavelength_nm": 1064.0,
    "elements": [
        {"uid": "hr", "kind": "mirror", "name": "HR"},
        {"uid": "air1", "kind": "space", "name": "Front gap", "length_mm": 5.0},
        {"uid": "gain", "kind": "space", "name": "Gain rod", "length_mm": 10.0, "n": 1.82, "medium_role": "gain"},
        {"uid": "air2", "kind": "space", "name": "Rear gap", "length_mm": 65.0},
        {"uid": "oc", "kind": "mirror", "name": "OC", "radius_mm": 250.0},
    ],
}

_SIMPLE_SINGLE_PASS_SYSTEM = {
    "mode": "single_pass",
    "wavelength_nm": 1064.0,
    "input_radius_mm": 0.5,
    "elements": [
        {"uid": "s1", "kind": "space", "name": "Input space", "length_mm": 40.0},
        {"uid": "l1", "kind": "lens", "name": "Focus lens", "focal_mm": 100.0},
        {"uid": "s2", "kind": "space", "name": "Focus space", "length_mm": 100.0},
    ],
}

_SIMPLE_SINGLE_PASS_LAYOUT = {
    "system": _SIMPLE_SINGLE_PASS_SYSTEM,
    "observation_planes": [
        {"uid": "exit", "name": "Exit plane", "position_reference": "fixed_z", "z_mm": 140.0}
    ],
}

_SIMPLE_CAVITY_LAYOUT = {
    "system": _SIMPLE_CAVITY_SYSTEM,
    "observation_planes": [
        {"uid": "mid", "name": "Mid plane", "position_reference": "fixed_z", "z_mm": 40.0}
    ],
}

_DUAL_BEAM_LAYOUT = {
    "system": {
        "mode": "single_pass",
        "wavelength_nm": 1064.0,
        "input_radius_mm": 0.4,
        "elements": [
            {"uid": "s1", "kind": "space", "name": "Bench", "length_mm": 50.0},
            {"uid": "gain", "kind": "space", "name": "Crystal", "length_mm": 10.0, "n": 1.82, "medium_role": "gain"},
        ],
    },
    "incident_paths": [
        {
            "uid": "pump",
            "name": "Pump beam",
            "target_uid": "gain",
            "wavelength_nm": 808.0,
            "target_n": 1.82,
            "shared_index_wavelength_nm": 808.0,
            "tangential": {"radius_mm": 0.3, "wavefront": "waist", "m2": 1.0},
            "launch_ray": {},
            "power_budget": {
                "wavelength_nm": 808.0,
                "stages": [{"scope": "host", "element_uid": "gain", "law": {
                    "mode": "bulk", "entry": {"low": 1.0}, "exit": {"low": 1.0}, "alpha_per_mm": {"low": 0.09},
                }}],
            },
            "elements": [
                {"uid": "p1", "kind": "space", "name": "Pump space", "length_mm": 50.0},
            ],
        }
    ],
    "observation_planes": [
        {"uid": "entry", "name": "Crystal entry", "target_uid": "gain", "depth_mm": 0.0}
    ],
}

_PORT_NETWORK_LAYOUT = {
    "system": {"mode": "single_pass", "wavelength_nm": 1064.0, "elements": []},
    "network": {
        "components": [
            {
                "uid": "bs1",
                "name": "50/50 Coupler",
                "model": {
                    "kind": "coupler",
                    "through_fraction": 0.5,
                },
            }
        ],
        "links": [],
        "drives": [
            {
                "at": {"component": "bs1", "port": "1"},
                "power_w": 1.0,
                "profile": {
                    "kind": "gaussian",
                    "tangential": {"radius_mm": 0.5, "wavefront": "waist", "m2": 1.0},
                },
            }
        ],
    },
}

_SAMPLE_CW_WAVEFORM = {
    "time_ns": [0.0, 10.0],
    "channels": [
        {
            "uid": "fundamental",
            "wavelength_nm": 1064.0,
            "power_w": [10.0, 10.0],
        }
    ],
}

_SAMPLE_WAVEFORM = {
    "time_ns": [0.0, 5.0, 10.0, 15.0, 20.0],
    "channels": [
        {
            "uid": "fundamental",
            "wavelength_nm": 1064.0,
            "power_w": [0.0, 500.0, 1000.0, 500.0, 0.0],
        }
    ],
}

_SAMPLE_TWO_COLOR_WAVEFORM = {
    "time_ns": [0.0, 5.0, 10.0, 15.0, 20.0],
    "channels": [
        {"uid": "w1", "wavelength_nm": 1064.0, "power_w": [0.0, 500.0, 1000.0, 500.0, 0.0]},
        {"uid": "w2", "wavelength_nm": 532.0, "power_w": [0.0, 100.0, 200.0, 100.0, 0.0]},
    ],
}

_SAMPLE_INTENSITY_MAP = {
    "x_edges_mm": [-1.0, -0.5, 0.0, 0.5, 1.0],
    "y_edges_mm": [-1.0, -0.5, 0.0, 0.5, 1.0],
    "values": [
        [0.1, 0.3, 0.3, 0.1],
        [0.3, 1.0, 1.0, 0.3],
        [0.3, 1.0, 1.0, 0.3],
        [0.1, 0.3, 0.3, 0.1],
    ],
    "signal_unit": "W/mm^2",
    "x_label": "x / mm",
    "y_label": "y / mm",
}

_SAMPLE_COHERENT_FIELD = {
    "schema_version": 1,
    "wavelength_nm": 1064.0,
    "tangential": {"radius_mm": 0.5, "curvature_mm": None, "center_mm": 0.0, "reduced_slope": 0.0},
    "sagittal": {"radius_mm": 0.5, "curvature_mm": None, "center_mm": 0.0, "reduced_slope": 0.0},
    "operations": [
        {
            "name": "Free space",
            "uid": "s1",
            "length_mm": 50.0,
            "sections": [{"kind": "medium", "length_mm": 50.0, "index": 1.0}],
        }
    ],
    "plane": {"plane_uid": "exit", "name": "Exit", "beam_uid": "primary", "z_mm": 50.0},
    "distance_mm": 50.0,
    "model_notes": [],  # Propagated model limitations only. This synthetic field has no upstream warnings.
}

_STAGES_UV_EXAMPLE = {
    "title": "1064 -> 532 + 1064 -> 355 -> 266 nm UV cascade",
    "wavelength_nm": 1064.0,
    "stages": [
        {"type": "cw_or_q_oscillator", "thermal": False},
        {
            "type": "frequency_conversion_stage",
            "label": "SFG 355 nm",
            "operation": "sfg",
            "second_nm": 532.0,
            "crystal": {"length_mm": 5.0, "effective_area_mm2": 0.05},
            "seeds": [{"uid": "seed", "wavelength_nm": 532.0, "power_w": 0.2}],
        },
        {
            "type": "frequency_conversion_stage",
            "label": "DUV 266 nm",
            "operation": "sfg",
            "second_nm": 1064.0,
            "second_channel": "fundamental",
            "channel_uid": "uv",
            "crystal": {"length_mm": 3.0, "effective_area_mm2": 0.05, "spectator_index_model": "bbo_o"},
        },
        {"type": "delivery_and_receiver_stage"},
    ],
}


BUILTIN_MINIMAL_EXAMPLES: dict[str, dict] = {
    "optical_project": {
        "title": "Plane-concave cavity",
        "system": {
            "mode": "standing_wave",
            "wavelength_nm": 1064.0,
            "elements": [
                {"kind": "mirror", "name": "HR"},
                {"kind": "space", "name": "Gap", "length_mm": 80.0},
                {"kind": "mirror", "name": "OC", "radius_mm": 250.0},
            ],
        },
    },
    "optical_scan_1d": {
        "system": {
            "mode": "standing_wave",
            "wavelength_nm": 1064.0,
            "elements": [
                {"kind": "mirror", "name": "HR"},
                {"kind": "space", "name": "Gap", "length_mm": 80.0},
                {"kind": "mirror", "name": "OC", "radius_mm": 250.0},
            ],
        },
        "element_index": 1,
        "parameter": "length_mm",
        "start": 40.0,
        "stop": 240.0,
        "count": 11,
    },
    "optical_scan_2d": {
        "system": {
            "mode": "standing_wave",
            "wavelength_nm": 1064.0,
            "elements": [
                {"kind": "mirror", "name": "HR"},
                {"kind": "space", "name": "Gap", "length_mm": 80.0},
                {"kind": "mirror", "name": "OC", "radius_mm": 250.0},
            ],
        },
        "x": {"element_index": 1, "parameter": "length_mm", "start": 40.0, "stop": 200.0, "count": 5},
        "y": {"element_index": 2, "parameter": "radius_mm", "start": 150.0, "stop": 350.0, "count": 5},
    },
    "system_chain": _STAGES_UV_EXAMPLE,
    "system_chain_simple": _STAGES_UV_EXAMPLE,
    "study_matrix": {
        "method": "coupled_laser_scan",
        "base_inputs": {
            "operation": "cw",
            "medium_preset": "Nd:YVO4 (a-cut, 1 at%, π)",
            "pump_powers_w": [30.0],
            "cavity_length_mm": 80.0,
            "crystal_start_mm": 4.0,
            "gain_length_mm": 10.0,
            "output_radius_mm": 250.0,
            "pump_radius_mm": 0.4,
            "absorption_fraction": 0.95,
            "pump_yield": 0.95,
        },
        "axes": [
            {"field": "output_transmission", "values": [0.05, 0.10, 0.15], "label": "T_oc"},
            {"field": "roundtrip_passive_loss", "values": [0.01, 0.02, 0.03], "label": "Loss"},
        ],
        "metrics": ["rows.0.output_w", "rows.0.thermal_focal_mm"],
    },
}


STUDY_MINIMAL_EXAMPLES: dict[str, dict] = {
    "absorbed_mode_area": {"layout": _DUAL_BEAM_LAYOUT, "signal_uid": "primary", "pump_uid": "pump"},
    "active_q_gate_transmission": {"time_ns": 10.0, "q_open_loss": 0.01, "q_closed_loss": 0.9, "q_opening_ns": 5.0, "q_hold_open_ns": 400.0, "q_closing_ns": 5.0},
    "active_q_switch": {"pump_power_w": 20.0, "repetition_rate_hz": 10000.0, "output_coupler_transmission": 0.15},
    "aligned_lens_power": {"wavelength_nm": 1064.0, "tangential_dpt": 10.0, "sagittal_dpt": 10.0},
    "analyze_cavity_misalignment": {
        "system": _SIMPLE_CAVITY_SYSTEM,
        "errors": [{"uid": "oc", "tilt_t_urad": 100.0}],
        "probe_positions_mm": [0.0, 40.0],
    },
    "analyze_observation_planes": _SIMPLE_SINGLE_PASS_LAYOUT,
    "analyze_optical_system": _SIMPLE_SINGLE_PASS_SYSTEM,
    "assemble_ray_bundle": {
        "plane": "entry",
        "medium_n": 1.0,
        "x_mm": [-0.2, 0.0, 0.2],
        "y_mm": [0.0, 0.0, 0.0],
        "directions": "slopes",
        "direction_x": [-0.01, 0.0, 0.01],
        "direction_y": [0.0, 0.0, 0.0],
        "weighting": "equal_flux",
    },
    "caird_analysis": {
        "series": [
            {"output_coupler_T_pct": 5.0, "slope_efficiency": 0.35},
            {"output_coupler_T_pct": 10.0, "slope_efficiency": 0.44},
            {"output_coupler_T_pct": 20.0, "slope_efficiency": 0.51},
        ]
    },
    "compare_intensity_maps": {
        "reference": _SAMPLE_INTENSITY_MAP,
        "observed": _SAMPLE_INTENSITY_MAP,
        "offset_x_mm": 0.0,
        "offset_y_mm": 0.0,
        "rotation_deg": 0.0,
        "flip_y": False,
    },
    "compare_pulse_surface_load": {
        "waveform": _SAMPLE_WAVEFORM,
        "operating": {
            "optic": "Synthetic OC front AR",
            "profile": "gaussian_1e2",
            "radius_x_mm": 0.5,
            "radius_y_mm": 0.5,
            "repetition_hz": 10000.0,
            "pulses_per_site": 1000,
            "incidence_deg": 0.0,
            "polarization": "linear",
        },
        "threshold": {
            "optic": "Synthetic OC front AR", "profile": "gaussian_1e2",
            "radius_x_mm": 0.5, "radius_y_mm": 0.5, "repetition_hz": 10000.0,
            "pulses_per_site": 1000, "incidence_deg": 0.0, "polarization": "linear",
            "wavelength_nm": 1064.0, "fwhm_ns": [9.0, 11.0], "peak_fluence_j_cm2": 0.1,
            "source": "Synthetic regression fixture only. Not a measured or rated damage threshold.",
        },
        "registration_basis": "Synthetic comparison with matching spots in the incidence plane",
    },
    "compare_section_modes": {"plane_uid": "entry", "second_beam_uid": "pump", "layout": _DUAL_BEAM_LAYOUT},
    "compare_transverse_centers": {
        "observed": {"x_mm": 0.1, "y_mm": -0.05},
        "reference": {"plane_uid": "exit", "beam_uid": "primary", "launch_basis": "ideal_on_axis", "t_mm": 0.0, "s_mm": 0.0},
        "registration": {"offset_x_mm": 0.0, "offset_y_mm": 0.0, "rotation_deg": 0.0, "flip_y": False},
    },
    "compute_coating": {
        "config": {
            "mode": "exact_stack",
            "query_wavelengths_nm": [1064.0],
            "aoi_deg": 0.0,
            "polarization": "avg",
            "stack": {
                "incident": 1.0,
                "substrate": 1.45,
                "layers": [{"n": 1.38, "thickness_nm": 193.0}],
            },
        }
    },
    "compute_phase_match": {"crystal": "bbo", "lambda1_nm": 1064.0, "pm_type": "I"},
    "continuous_power_waveform": {"power_w": 10.0, "wavelength_nm": 1064.0},
    "coupled_laser_scan": {
        "operation": "cw",
        "medium_preset": "Nd:YVO4 (a-cut, 1 at%, π)",
        "pump_powers_w": [20.0],
        "cavity_length_mm": 80.0,
        "crystal_start_mm": 4.0,
        "gain_length_mm": 8.0,
        "output_radius_mm": 250.0,
        "output_transmission": 0.10,
        "roundtrip_passive_loss": 0.02,
        "probe_positions_mm": [40.0],
    },
    "crystal_directional_conversion": {"material": "bbo", "first_nm": 1064.0, "second_nm": 1064.0, "pm_type": "I"},
    "cw_roundtrip_balance": {
        "curve": {
            "pump_nm": 808.0,
            "signal_nm": 1064.0,
            "absorbed_w": [0.0, 5.0, 10.0, 20.0],
            "log_gain": [0.0, 0.15, 0.30, 0.60],
            "method": "four_level_modal_gain",
        },
        "signal_nm": 1064.0,
        "traversals": 2,
        "survival": [0.85, 0.88],
    },
    "cw_saturated_output": {"pump_power_w": 20.0, "output_coupler_transmission": 0.10, "roundtrip_passive_loss": 0.02},
    "cw_traveling_amplifier": {"waveform": _SAMPLE_CW_WAVEFORM, "small_signal_power_gain": 3.0},
    "faraday_isolator": {"wavelength_nm": 1064.0},
    "fiber_pump_imaging": {
        "pump_wavelength_nm": 808.0,
        "core_diameter_um": 400.0,
        "fiber_na": 0.22,
        "source_z_mm": 0.0,
        "collimator_z_mm": 30.0,
        "collimator_f_mm": 30.0,
        "focus_lens_z_mm": 100.0,
        "focus_f_mm": 50.0,
        "crystal_front_mm": 148.0,
        "crystal_length_mm": 10.0,
        "pump_index": 2.18,
    },
    "findlay_clay_analysis": {
        "series": [
            {"output_coupler_T_pct": 5.0, "threshold_pump": 1.4},
            {"output_coupler_T_pct": 10.0, "threshold_pump": 2.3},
            {"output_coupler_T_pct": 20.0, "threshold_pump": 4.2},
        ]
    },
    "fit_beam_caustic": {
        "z_mm": [-40.0, -20.0, 0.0, 20.0, 40.0],
        "radius_mm": [0.45, 0.28, 0.20, 0.28, 0.45],
        "wavelength_nm": 1064.0,
        "medium_n": 1.0,
        "data_source": "Synthetic radii in air",
    },
    "fit_power_curve": {
        "pump_w": [1.0, 2.0, 5.0, 10.0, 15.0, 20.0],
        "output_w": [0.0, 0.1, 1.6, 4.2, 6.8, 9.4],
        "pump_basis": "incident",
    },
    "fit_transverse_registration": {
        "observed_x_mm": [0.0, 1.0, 0.0],
        "observed_y_mm": [0.0, 0.0, 1.0],
        "reference_x_mm": [0.1, 1.1, 0.1],
        "reference_y_mm": [-0.1, -0.1, 0.9],
    },
    "four_level_modal_gain": {
        "pump_nm": 808.0,
        "signal_nm": 1064.0,
        "emission_cm2": 2.8e-19,
        "lifetime_us": 230.0,
        "pump_yield": 0.95,
        "area_mm2": 0.28,
        "max_absorbed_w": 20.0,
    },
    "frantz_nodvik_amplifier": {"waveform": _SAMPLE_WAVEFORM, "small_signal_power_gain": 5.0},
    "gaussian_fiber_injection": {"incident_w": 10.0, "incident_radius_um": 5.0, "mode_field_diameter_um": 10.4},
    "hermite_gaussian_cavity_mode": {"layout": _SIMPLE_CAVITY_LAYOUT, "m": 1, "n": 0, "element_index": 0},
    "intracavity_shg_cw": {"small_signal_log_gain": 0.3, "saturation_power_w": 10.0, "passive_loss": 0.01, "coefficient_per_w": 0.001},
    "lens_focal_intensity": {
        "amplitude": {"attachment_id": 1},
        "zero_phase": True,
        "wavelength_nm": 1064.0,
        "focal_length_mm": 100.0,
        "pitch_x_um": 10.0,
        "pitch_y_um": 10.0,
        "row_direction": "positive_y",
        "basis": "Bind amplitude/complex_field file via local_files={'amplitude': '<path.npy/.csv/.tif>'}",
    },
    "lookup_laser_medium": {"material": "Nd:YAG"},
    "lookup_nonlinear_crystal": {"reference": "ktp_1064_type_ii"},
    "measure_image_moments": {
        "image": {"attachment_id": 1},
        "pitch_x_um": 5.5,
        "pitch_y_um": 5.5,
        "basis": "Bind image via local_files={'image': '<path_to_png_or_tif>'}",
    },
    "measured_modal_gain": {
        "pump_nm": 808.0,
        "signal_nm": 1064.0,
        "absorbed_w": [0.0, 5.0, 10.0],
        "power_ratio": [1.0, 1.35, 1.82],
    },
    "nanosecond_opo_model": {"pump_nm": 532.0, "signal_nm": 800.0, "length_mm": 10.0},
    "nonlinear_waveform_cascade": {
        "waveform": _SAMPLE_WAVEFORM,
        "stages": [
            {
                "ports": ["fundamental", "harmonic"],
                "model": {
                    "process": "shg",
                    "material": "BBO",
                    "length_mm": 5.0,
                    "effective_area_mm2": 0.2,
                    "temperature_c": 25.0,
                    "valid_temperature_c": [20.0, 30.0],
                    "valid_wavelength_nm": [500.0, 1100.0],
                    "d_eff_pm_per_v": 2.0,
                    "fundamental_nm": 1064.0,
                    "n_fundamental": 1.655,
                    "n_harmonic": 1.655,
                },
            }
        ],
    },
    "passive_q_switch": {"pump_power_w": 5.0, "initial_transmission": 0.95, "output_coupler_transmission": 0.05},
    "predict_caustic_widths": {
        "geometry": {
            "waist_radius_mm": 0.2,
            "waist_z_mm": 0.0,
            "divergence_half_angle_rad": 0.002,
            "sampled_range_mm": [-40.0, 40.0],
        },
        "positions_mm": [-20.0, 0.0, 20.0, 40.0],
    },
    "prepare_crystal_drive": {
        "waveform": _SAMPLE_WAVEFORM,
        "seeds": [{"uid": "seed", "wavelength_nm": 532.0, "power_w": 0.2}],
    },
    "principal_axis_transmission": {"wavelength_nm": 1064.0, "angle_deg": 0.0, "first_transmission": 1.0, "second_transmission": 0.0},
    "propagate_coherent_field": {"layout": _SIMPLE_SINGLE_PASS_LAYOUT, "plane_uid": "exit", "window_mm": 4.0, "samples": 256},
    "propagate_paraxial_sections": {
        "input_air": {
            "frame": "air.aligned-forward-ts.v2",
            "wavelength_nm": 1064.0,
            "tangential": {"radius_mm": 0.5, "wavefront": "waist", "m2": 1.0},
            "sagittal": {"radius_mm": 0.5, "wavefront": "waist", "m2": 1.0},
        },
        "sections": [{"length_mm": 50.0, "next_medium_n": 1.5}, {"length_mm": 10.0, "next_medium_n": 1.0}],
    },
    "propagate_ray_bundle": {
        "layout": _SIMPLE_SINGLE_PASS_LAYOUT,
        "plane_uid": "exit",
        "samples": 8,
        "input_support": {
            "plane": "entry",
            "medium_n": 1.0,
            "x_mm": [-0.2, 0.2],
            "y_mm": [-0.2, 0.2],
            "p_t": [-0.02, 0.02],
            "p_s": [-0.02, 0.02],
        },
    },
    "pump_budget_operating_points": {
        "budget": {
            "revision": "rev1",
            "path_uid": "pump",
            "scope": "host",
            "element_uid": "gain",
            "wavelength_nm": 808.0,
            "length_mm": 10.0,
            "incident_w": [20.0, 20.0],
            "absorbed_w": [18.0, 18.0],
            "local_absorbed_fraction": [0.9, 0.9],
        }
    },
    "radial_heat_balance": {
        "absorbed_w": [10.0, 20.0], "heat_fraction": [0.24, 0.28], "length_mm": 10.0, "radius_mm": 2.0,
        "conductivity": 10.0, "zone_edges_mm": [2.0], "relative_density": [1.0],
        "side_conductance": 2000.0, "basis": "Synthetic cylinder with uniform heating and side cooling",
    },
    "resolved_crystal_pulse": {
        "waveform": _SAMPLE_TWO_COLOR_WAVEFORM,
        "resolved_model": {
            "material": "BBO",
            "length_mm": 5.0,
            "effective_area_mm2": 0.1,
            "temperature_c": 25.0,
            "valid_temperature_c": [20.0, 30.0],
            "valid_wavelength_nm": [350.0, 1100.0],
            "d_eff_pm_per_v": 2.0,
            "first_nm": 1064.0,
            "second_nm": 532.0,
            "n_first": 1.655,
            "n_second": 1.675,
            "n_sum": 1.662,
        },
        "ports": ["w1", "w2", "sum"],
    },
    "sample_coherent_intensity_map": {"field": _SAMPLE_COHERENT_FIELD, "window_mm": 4.0, "samples": 256},
    "sample_phase_space_source": {
        "plane": "fiber_exit",
        "medium_n": 1.0,
        "position_shape": "ellipse",
        "width_t_mm": 0.4,
        "width_s_mm": 0.4,
        "angular_shape": "ellipse",
        "na_t": 0.22,
        "samples": 256,
    },
    "scan_bound_thermal_cavity": {
        "layout": _SIMPLE_CAVITY_LAYOUT,
        "gain_uid": "gain",
        "pump": {
            "revision": "rev1",
            "path_uid": "pump",
            "scope": "host",
            "element_uid": "gain",
            "length_mm": 10.0,
            "pump_nm": 808.0,
            "pump_power_w": 20.0,
            "pump_powers_w": [20.0],
            "absorption_fraction": 0.9,
            "pump_radius_mm": 0.3,
            "assumptions": ["Minimal bound thermal cavity example."],
        },
        "conditions": {"operation": "cw", "output_transmission": 0.10},
    },
    "scan_saved_thermal_cavity": {
        "layout": _SIMPLE_CAVITY_LAYOUT,
        "gain_uid": "gain",
        "conditions": {"operation": "cw", "pump_powers_w": [20.0], "output_transmission": 0.10},
    },
    "search_coupled_laser_targets": {
        "design": {"operation": "cw", "pump_powers_w": [20.0]},
        "target_output_w": 8.0,
        "pump_min_w": 10.0,
        "pump_max_w": 30.0,
        "max_evaluations_per_candidate": 12,
        "candidates": [
            {"cavity_length_mm": 120.0, "output_radius_mm": 300.0, "output_transmission": 0.15, "pump_radius_mm": 0.4}
        ],
    },
    "side_cooled_crystal_response": {"deposited_w": 5.0, "probe_radius_mm": 0.3},
    "single_pass_dfg_opa": {
        "material": "BBO",
        "length_mm": 5.0,
        "effective_area_mm2": 0.2,
        "temperature_c": 25.0,
        "valid_temperature_c": [20.0, 30.0],
        "valid_wavelength_nm": [500.0, 2000.0],
        "d_eff_pm_per_v": 2.0,
        "pump_nm": 532.0,
        "signal_nm": 800.0,
        "n_pump": 1.675,
        "n_signal": 1.660,
        "n_idler": 1.648,
        "pump_w": 1000.0,
        "signal_w": 1.0,
    },
    "single_pass_raman": {
        "material": "KGW",
        "length_mm": 20.0,
        "effective_area_mm2": 0.1,
        "temperature_c": 25.0,
        "valid_temperature_c": [20.0, 30.0],
        "valid_wavelength_nm": [1000.0, 1200.0],
        "pump_nm": 1064.0,
        "raman_shift_cm1": 901.0,
        "gain_m_per_w": 3.3e-11,
        "pump_w": 1e5,
        "stokes_seed_w": 0.01,
    },
    "single_pass_sfg": {
        "material": "BBO",
        "length_mm": 5.0,
        "effective_area_mm2": 0.2,
        "temperature_c": 25.0,
        "valid_temperature_c": [20.0, 30.0],
        "valid_wavelength_nm": [350.0, 1100.0],
        "d_eff_pm_per_v": 2.0,
        "first_nm": 1064.0,
        "second_nm": 532.0,
        "n_first": 1.655,
        "n_second": 1.675,
        "n_sum": 1.662,
        "first_w": 100.0,
        "second_w": 50.0,
    },
    "single_pass_shg": {
        "material": "KTP",
        "length_mm": 5.0,
        "effective_area_mm2": 0.5,
        "temperature_c": 25.0,
        "valid_temperature_c": [20.0, 30.0],
        "valid_wavelength_nm": [500.0, 1100.0],
        "d_eff_pm_per_v": 3.0,
        "fundamental_nm": 1064.0,
        "n_fundamental": 1.75,
        "n_harmonic": 1.75,
        "fundamental_w": 100.0,
    },
    "solve_port_network": {
        "wavelength_nm": 1064.0,
        "components": [{"uid": "bs1", "name": "50/50 Coupler", "model": {"kind": "coupler", "through_fraction": 0.5}}],
        "links": [],
        "drives": [{"at": {"component": "bs1", "port": "1"}, "power_w": 1.0}],
    },
    "spatial_port_field": {
        "layout": _PORT_NETWORK_LAYOUT,
        "detector": {"component": "bs1", "port": "3"},
        "window_mm": 4.0,
        "samples": 64,
    },
    "transform_limited_input": {"wavelength_nm": 800.0, "energy_j": 1e-6, "fwhm_fs": 100.0},
    "ultrafast_dispersion_compressor": {"wavelength_nm": 800.0, "elements": [{"kind": "chirped_mirror", "passes": 4, "gdd_fs2": -500.0}]},
    "ultrafast_pulse_propagation": {"wavelength_nm": 800.0, "length_mm": 2.0},
    "waveform_receiver_readout": {
        "waveform": _SAMPLE_WAVEFORM,
        "channel_uid": "fundamental",
        "wavelength_nm": 1064.0,
        "receiver_label": "Exit power meter",
    },
}


def minimal_example_for(name: str, model_cls: type[BaseModel] | None = None) -> dict | None:
    if name in BUILTIN_MINIMAL_EXAMPLES:
        return copy.deepcopy(BUILTIN_MINIMAL_EXAMPLES[name])
    if name in STUDY_MINIMAL_EXAMPLES:
        return copy.deepcopy(STUDY_MINIMAL_EXAMPLES[name])
    if model_cls is not None:
        if all(not f.is_required() for f in model_cls.model_fields.values()):
            return {}
    return None
