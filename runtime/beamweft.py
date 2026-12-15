"""Standalone full-capability BeamWeft optical solver toolkit (CLI + stdio MCP server)."""

import argparse
import hashlib
import json
import math
import mimetypes
import os
import shutil
import zipfile
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

# Isolate this standalone process from the desktop library and its provider settings.
KIT_ROOT = Path(__file__).resolve().parents[1]
ENGINE = KIT_ROOT / "engine"
source_checkout = not ENGINE.is_dir() and (KIT_ROOT / "build.py").is_file()
if source_checkout:
    from source_checkout import engine_checkout

    ENGINE = engine_checkout(KIT_ROOT) / "backend"
sys.path.insert(0, str(ENGINE))
TOOLKIT_VERSION = (KIT_ROOT / "VERSION").read_text(encoding="ascii").strip()
os.environ["BEAMWEFT_NO_DOTENV"] = "1"
os.environ["DATABASE_URL"] = "sqlite://"

from profile_plot import (
    render_chain_layout,
    render_chain_overview_png,
    render_chain_profile,
    render_intensity_2d,
    render_optical_layout,
    render_overview_png,
    render_profile,
    render_scan_1d,
    render_scan_2d,
    render_study_chart,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app import license_edition
from app.auth.security import Principal
from app.case_package import write_package
from app.open_case import open_stream
from app.storage_paths import database_path
from sqlalchemy.engine import URL
from app.commercial_license import MAX_LICENSE_SIZE, LicenseError, install_license, license_status, require_entitlement
from app.database import Base
from app.models import Attachment, CaseModule, CaseModuleFile, ExperimentCase, GeneratedContent
from app.physics.materials import (
    MaterialError, available_materials, index_info, load_materials,
)
from app.version import APP_VERSION
# Load the numerical DLLs before the MCP reader thread blocks in Windows stdio.
from app.workbench.chain_graph import ChainSubmission, SystemChain, receiver_intensity, run_chain, save_chain
from app.workbench.optics import OpticalScan, OpticalScan2D, scan_system, scan_system_2d
from app.workbench.projects import OpticalProject, SaveProject, save_project, current_project_input
from app.workbench.studies import BUILTINS, run_study
from app.workbench.study_categories import study_category as _study_category


# Open-source builds run with COMMERCIAL_BUILD = False and all deterministic solvers unlocked.


def study_registry():
    return {study.name: (study, "BeamWeft") for study in BUILTINS}


def _cavity_type(mode):
    return {"ring": "ring", "standing_wave": "linear"}.get(mode, "custom")


def activation_help():
    launcher = r'py -3 "$env:LOCALAPPDATA\BeamWeft\AgentToolkit\launch.py"'
    return f"设备码：{launcher} --license-status。导入许可证：{launcher} --activate <file.beamlicense>。"


def _require_toolkit_license():
    try:
        require_entitlement("toolkit")
    except LicenseError as exc:
        raise LicenseError(exc.reason, f"{exc} {activation_help()}") from exc


def entitlement():
    status = license_status("toolkit")
    if not license_edition.COMMERCIAL_BUILD:
        return {
            "edition": "open_source",
            "product": "toolkit",
            "active": True,
            "reason": "open_source",
            "message": "BeamWeft Open-Source Edition (Apache-2.0): all deterministic solvers unlocked without activation.",
            "device": None,
            "valid_until": None,
            "recovery": None,
        }
    # MCP callers need a device request and validity date, not the merchant's order records.
    visible = {key: status.get(key) for key in ("edition", "product", "active", "reason", "message", "device", "valid_until")}
    return {**visible, "recovery": activation_help() if not status["active"] else None}


def activate(path):
    if isinstance(path, str) and path.lstrip().startswith("{"):
        return install_license(path, "toolkit")
    with Path(path).expanduser().open("rb") as stream:
        data = stream.read(MAX_LICENSE_SIZE + 1)
    if len(data) > MAX_LICENSE_SIZE:
        raise ValueError("授权文件过大。请导入商家交付的 BeamWeft 授权文件。")
    return install_license(data.decode("utf-8-sig"), "toolkit")


def _json_clean(value):
    """Convert numpy/scalar edge cases to strict JSON-safe Python types."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "item") and callable(value.item):
        return _json_clean(value.item())
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_clean(v) for v in value]
    return value


def _scan_landmarks(rows):
    if not rows or not isinstance(rows[0], dict) or "value" not in rows[0]:
        return {}
    selected = {0, len(rows) - 1}
    for plane in ("tangential", "sagittal"):
        last = None
        observables = {}
        for i, row in enumerate(rows):
            data = row.get(plane) or {}
            stable = data.get("stable")
            if i and stable != last:
                selected.update((i - 1, i))
            last = stable
            for key, value in (("m", data.get("m")), ("radius", (data.get("output") or {}).get("radius_mm"))):
                if isinstance(value, (int, float)) and math.isfinite(value):
                    observables.setdefault(key, []).append((value, i))
        for values in observables.values():
            selected.update((min(values)[1], max(values)[1]))
    return {"landmarks": [{"index": i, "row": rows[i]} for i in sorted(selected)]}


def _compact_inline(value, *, max_list=200, depth=0):
    """Keep MCP/CLI inline return compact while full untruncated data lives in artifacts on disk."""
    if depth > 6:
        return "<nested-in-artifact>"
    if isinstance(value, list):
        if len(value) > max_list:
            sample = [_compact_inline(value[0], max_list=12, depth=depth + 1),
                      _compact_inline(value[-1], max_list=12, depth=depth + 1)]
            return {"_truncated_length": len(value), "first_and_last": sample, **_scan_landmarks(value),
                    "note": "Full array saved in result.json / run.json"}
        if value and isinstance(value[0], list) and len(value) * len(value[0]) > 400:
            return {"_truncated_2d_shape": [len(value), len(value[0])],
                    "note": "Full 2D grid saved in result.json / receiver artifact"}
        return [_compact_inline(v, max_list=max_list, depth=depth + 1) for v in value]
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in {"intensity", "field_real", "field_imag", "samples"} and isinstance(v, list) and len(v) > 30:
                out[k] = {"_truncated_length": len(v), "note": "Full array saved in artifact"}
            else:
                out[k] = _compact_inline(v, max_list=max_list, depth=depth + 1)
        return out
    return _json_clean(value)


def save_json(value, path):
    path.write_text(json.dumps(_json_clean(value), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def _run_root(output):
    root = Path(output).expanduser().resolve() if output else Path.home() / "BeamWeft-Runs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def example_model():
    return {
        "title": "Gaussian beam through a thin lens",
        "assumptions": ["Synthetic reference, not an experimental measurement.",
                        "Monochromatic paraxial fundamental Gaussian beam at a waist in air."],
        "system": {
            "mode": "single_pass", "wavelength_nm": 780, "input_radius_mm": 0.5, "samples_per_segment": 60,
            "elements": [
                {"name": "Input to lens", "kind": "space", "length_mm": 25},
                {"name": "Converging lens", "kind": "lens", "focal_mm": 80},
                {"name": "Lens to detector", "kind": "space", "length_mm": 120},
            ],
        },
    }


def capabilities(include_schema=False):
    reg = study_registry()
    info = {
        "name": "BeamWeft Agent Toolkit",
        "version": TOOLKIT_VERSION,
        "engine_version": APP_VERSION,
        "transport": "local stdio",
        "tools": [
            "beamweft_capabilities", "beamweft_catalog", "beamweft_schema", "beamweft_materials",
            "beamweft_run", "beamweft_scan", "beamweft_study", "beamweft_chain", "beamweft_render",
            "beamweft_example", "beamweft_license_status", "beamweft_inspect_package", "beamweft_license_activate",
        ],
        "study_count": len(reg),
        "material_count": len(available_materials()),
        "capabilities": [
            "Evaluate editable optical projects (single-pass, standing-wave, ring, incident paths, observation planes, port networks)",
            "Run 1D and 2D paraxial parameter scans (stability windows, waist and spot maps)",
            f"Run all {len(reg)} deterministic BeamWeft physics studies: thermo-resonator, active Q-switch, Frantz-Nodvik amplifier, SHG/SFG/Raman (1D & 2D), phase matching, TMM coatings, Fresnel coherent diffraction, ray bundles, caustic/power/image fitting, surface fluence load",
            "Run multi-section SystemChain graphs (pump -> thermal cavity -> Q-switch -> nonlinear/Raman -> 2D spatial snapshots -> receivers)",
            "Query offline Sellmeier/Cauchy material dispersion library",
            "Built-in publication visualization (SVG + PNG): optical bench layout schematics with spectral beam coloring, T/S radius profiles, 1D/2D stability maps, 1D study curves, 2D transverse intensity heatmaps, and SystemChain overviews (light & dark themes)",
            "Export editable project.beamweft and reproducible JSON inputs/results",
        ],
        "units": {"length": "mm", "wavelength": "nm", "radius": "mm", "power": "W", "energy": "J", "angle": "deg"},
        "example_input": example_model(),
        "usage": "Use beamweft_catalog to list all registered studies and beamweft_schema(target) to inspect exact input contracts on demand.",
        "scope": "Deterministic physics solvers with explicit convergence, conservation and validity receipts. "
                 "Cold-cavity stability alone never establishes lasing, output power or M².",
        "registered_device_runtime": find_spec("app.workbench.tools") is not None,
    }
    if include_schema:
        info["model_schema"] = OpticalProject.model_json_schema()
    return info


def catalog(category=None, query=None):
    reg = study_registry()
    q = (query or "").strip().casefold()
    cat_filter = (category or "").strip().casefold()
    items = []
    counts = {}
    for name, (study, provider) in sorted(reg.items()):
        cat = _study_category(name)
        counts[cat] = counts.get(cat, 0) + 1
        if cat_filter and cat != cat_filter:
            continue
        blob = f"{name} {study.title} {study.scope} {cat}".casefold()
        if q and q not in blob:
            continue
        items.append({
            "method": name,
            "version": study.version,
            "category": cat,
            "title": study.title,
            "scope": study.scope,
            "uses_local_files": bool(study.uses_original_files),
            "is_device_law": study.element_law is not None,
            "metrics": dict(study.metrics),
        })
    return {
        "toolkit_version": TOOLKIT_VERSION,
        "engine_version": APP_VERSION,
        "total_studies": len(reg),
        "matched": len(items),
        "categories": counts,
        "builtin_schemas": ["optical_project", "optical_scan_1d", "optical_scan_2d", "system_chain"],
        "studies": items,
    }


def describe_schema(target):
    key = str(target).strip()
    builtins = {
        "optical_project": ("OpticalProject", "Single-pass, standing-wave or ring layout with optional incident paths, observation planes and port network.", OpticalProject.model_json_schema),
        "optical_scan_1d": ("OpticalScan", "1D parameter scan over a single OpticalSystem element parameter.", OpticalScan.model_json_schema),
        "optical_scan_2d": ("OpticalScan2D", "2D parameter map over two OpticalSystem element parameters.", OpticalScan2D.model_json_schema),
        "system_chain": ("SystemChain", "Multi-section optical system graph connecting LayoutNodes and StudyNodes via ChainEdges and PhysicalLinks.", SystemChain.model_json_schema),
    }
    if key == "layout_ports":
        from app.workbench.project_outputs import layout_port_schema
        return {"target": key, "ports": layout_port_schema()}
    if key in builtins:
        title, scope, fn = builtins[key]
        return {"target": key, "kind": "builtin", "title": title, "scope": scope, "schema": fn()}
    reg = study_registry()
    if key not in reg:
        close = [name for name in sorted(reg) if key.casefold() in name.casefold()][:10]
        raise ValueError(f"Unknown target '{key}'. Use beamweft_catalog to list methods. Close matches: {close}")
    study, provider = reg[key]
    from app.workbench.studies import row_port_templates
    desc = study.describe(provider)
    return {
        "target": key,
        "kind": "study",
        "category": _study_category(key),
        "version": study.version,
        "title": study.title,
        "scope": study.scope,
        "uses_local_files": bool(study.uses_original_files),
        "metrics": dict(study.metrics),
        "input_ports": list(study.input_ports.keys()),
        "output_ports": list(study.output_ports.keys()),
        "schema": study.inputs.model_json_schema(),
        "row_outputs": row_port_templates(study),
        "input_summary_spec": desc.get("inputs", []),
    }


def query_materials(material=None, wavelength_nm=None, temperature_c=20.):
    data = load_materials()
    if not material:
        entries = []
        for key in available_materials():
            entry = data[key]
            lo, hi = entry.get("valid_range_um", [0.0, math.inf])
            entries.append({
                "key": key,
                "name": entry.get("name", key),
                "aliases": entry.get("aliases", []),
                "valid_range_nm": [round(lo * 1000, 3), round(hi * 1000, 3) if math.isfinite(hi) else None],
                "confidence": entry.get("confidence", "unknown"),
                "source": entry.get("source", ""),
            })
        return {"count": len(entries), "materials": entries}
    if wavelength_nm is None:
        key_q = str(material).strip().casefold()
        matches = []
        for key in available_materials():
            entry = data[key]
            names = [key, entry.get("name", ""), *entry.get("aliases", [])]
            if any(key_q in str(n).casefold() for n in names):
                lo, hi = entry.get("valid_range_um", [0.0, math.inf])
                matches.append({
                    "key": key,
                    "name": entry.get("name", key),
                    "aliases": entry.get("aliases", []),
                    "model": entry.get("model"),
                    "valid_range_nm": [round(lo * 1000, 3), round(hi * 1000, 3) if math.isfinite(hi) else None],
                    "confidence": entry.get("confidence", "unknown"),
                    "source": entry.get("source", ""),
                })
        return {"query": material, "matches": matches}
    try:
        info = index_info(material, float(wavelength_nm), temperature_c)
    except MaterialError as exc:
        raise ValueError(str(exc)) from exc
    dispersion = {}
    if info.in_range and math.isfinite(info.n) and info.wavelength_nm > 0:
        from app.physics.materials import group_index, gvd_fs2_per_mm, tod_fs3_per_mm

        dispersion = {
            "group_index": group_index(info.material, info.wavelength_nm, temperature_c),
            "gvd_fs2_per_mm": gvd_fs2_per_mm(info.material, info.wavelength_nm, temperature_c),
            "tod_fs3_per_mm": tod_fs3_per_mm(info.material, info.wavelength_nm, temperature_c),
        }
    entry = data[info.material]
    lo, hi = entry.get("valid_range_um", [0.0, math.inf])
    return _json_clean({
        "material": info.material,
        "name": entry.get("name", info.material),
        "wavelength_nm": info.wavelength_nm, "temperature_c": temperature_c, **dispersion,
        "n": info.n,
        "k": info.k,
        "in_range": info.in_range,
        "valid_range_nm": [round(lo * 1000, 3), round(hi * 1000, 3) if math.isfinite(hi) else None],
        "confidence": info.confidence,
        "source": info.source,
    })


def _is_bundle(value):
    return isinstance(value, (Path, str)) and Path(value).suffix.lower() == ".beamweft"


def _replay_bundle(package, output, kind=None, scan_options=None):
    with TemporaryDirectory(prefix="beamweft-replay-") as temp:
        with Path(package).expanduser().open("rb") as stream:
            folder, marker = open_stream(stream, Path(temp), hashlib.file_digest(stream, "sha256").hexdigest())
        engine = create_engine(URL.create("sqlite", database=str(database_path(folder))))
        context = (engine, marker["case_id"])
        try:
            with Session(engine) as db:
                records = db.query(GeneratedContent).filter_by(case_id=marker["case_id"]).order_by(GeneratedContent.id.desc())
                def latest(*types):
                    return records.filter(GeneratedContent.content_type.in_(types)).first()
                project = latest("optical_project", "optical_snapshot")
                chain = latest("system_chain")
                study = latest("scientific_study")
                if kind and kind.startswith("scan_"):
                    mode = kind[5:]
                    if scan_options is not None and project:
                        spec = {**scan_options, "system": project.content["project"]["system"]}
                    else:
                        scan = next((r for r in records.filter_by(content_type="optical_scan")
                                     if str(r.content.get("dimensions", 2)) + "d" == mode), None)
                        if scan is None:
                            raise ValueError("请选择扫描轴和范围，或打开已保存该维度扫描的工程。")
                        spec = scan.content["configuration"]
                    return run_scan(spec, mode, output, _context=context)
                if kind == "chain" or kind is None and marker.get("opening_chain_id"):
                    if chain is None:
                        raise ValueError("工程不包含全链路。")
                    return execute_chain(chain.content["graph"], output, _context=context)
                if project is not None and not marker.get("opening_study_id"):
                    return calculate(project.content["project"], output, _context=context)
                if chain and not study:
                    return execute_chain(chain.content["graph"], output, _context=context)
                if study:
                    data = study.content
                    return execute_study(data["definition"]["name"], data["inputs"], output, _context=context)
                raise ValueError("工程不包含可复算的光路、全链路或分析记录。")
        finally:
            engine.dispose()


def _case_session(context, title, mode):
    if context is not None:
        return context
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        case = ExperimentCase(title=title, cavity_type=_cavity_type(mode), goal="")
        db.add(case)
        db.commit()
        return engine, case.id


def calculate(model, output=None, *, _context=None):
    _require_toolkit_license()
    if _is_bundle(model):
        return _replay_bundle(model, output)
    model = _load_json_arg(model, "project")
    request = SaveProject.model_validate({"project": model, "change_note": "Computed with BeamWeft Agent Toolkit"})
    project = request.project
    if find_spec("app.workbench.tools") is None:
        elements = [element for path in (project.system, *project.incident_paths) for element in path.elements]
        devices = [component.model for component in project.network.components] if project.network else []
        if any(item.kind == "registered" for item in [*elements, *devices]):
            raise ValueError("该工程使用注册器件。请在装有对应器件扩展的 BeamWeft 完整工作台中计算，"
                             "或提供有依据的等效矩阵后用工具包重算。")
    root = _run_root(output)
    run_id = uuid4().hex
    destination = root / f"run-{run_id}"
    with TemporaryDirectory(dir=root, prefix=".beamweft-") as stage:
        folder = Path(stage) / "run"
        folder.mkdir()
        engine, case_id = _case_session(_context, project.title, project.system.mode)
        try:
            with Session(engine) as session:
                case = session.get(ExperimentCase, case_id)
                head = current_project_input(session, case_id, summary=True)
                if head:
                    request = request.model_copy(update={"base_revision_id": head["revision_id"]})
                saved = save_project(session, case.id, request)
                result = saved["analysis"]
                write_package(session, case, folder / "project.beamweft", Principal("agent-toolkit", "user"),
                              opening_revision_id=saved["revision_id"])
        finally:
            if _context is None:
                engine.dispose()
        save_json(saved["project"], folder / "model.json")
        save_json(result, folder / "result.json")
        artifacts = {"project": "project.beamweft", "model": "model.json", "result": "result.json"}
        layout_svg = render_optical_layout(saved["project"], result)
        if layout_svg:
            (folder / "layout.svg").write_text(layout_svg, encoding="utf-8")
            artifacts["layout"] = "layout.svg"
        plot = render_profile(project.title, result)
        if plot:
            (folder / "profile.svg").write_text(plot, encoding="utf-8")
            artifacts["profile"] = "profile.svg"
        overview = render_overview_png(saved["project"], result, title=project.title)
        if overview:
            (folder / "overview.png").write_bytes(overview)
            artifacts["overview"] = "overview.png"
        folder.rename(destination)

    planes = result.get("planes", {})
    summary_planes = {
        name: {key: plane[key] for key in ("output", "stable", "m", "waists", "message", "missing_inputs") if key in plane}
        for name, plane in planes.items()
    }
    return _json_clean({
        "run_id": run_id, "toolkit_version": TOOLKIT_VERSION, "engine_version": APP_VERSION,
        "status": result["status"], "mode": result.get("mode"),
        "wavelength_nm": result.get("wavelength_nm"), "stable_both_planes": result.get("stable_both_planes"),
        "planes": summary_planes,
        "input_issues": result.get("input_issues", []),
        "model_warnings": result.get("model_warnings", []),
        "scope": result.get("scope", []),
        "assumptions": saved["project"].get("assumptions", []),
        "artifacts": {role: str(destination / filename) for role, filename in artifacts.items()},
    })


def run_scan(scan, mode="1d", output=None, scan_options=None, *, _context=None):
    _require_toolkit_license()
    mode_key = str(mode).strip().lower()
    if mode_key not in {"1d", "2d"}:
        raise ValueError("Scan mode must be '1d' or '2d'.")
    if _is_bundle(scan):
        return _replay_bundle(scan, output, "scan_" + mode_key, scan_options)
    scan = _load_json_arg(scan, "scan_" + mode_key)
    result = scan_system(scan) if mode_key == "1d" else scan_system_2d(scan)
    root = _run_root(output)
    run_id = uuid4().hex
    destination = root / f"scan-{mode_key}-{run_id}"
    with TemporaryDirectory(dir=root, prefix=".beamweft-") as stage:
        folder = Path(stage) / "run"
        folder.mkdir()
        save_json(scan, folder / "scan.json")
        save_json(result, folder / "result.json")
        title = f"Optical scan {mode_key.upper()}"
        engine, case_id = _case_session(_context, title, scan["system"]["mode"])
        try:
            with Session(engine) as db:
                case = db.get(ExperimentCase, case_id)
                head = current_project_input(db, case.id)
                data = {**(head["project"] if head else {"title": title}), "system": scan["system"]}
                project = save_project(db, case.id, SaveProject(project=data, change_note="Toolkit scan input",
                                       base_revision_id=head["revision_id"] if head else None))
                db.add(GeneratedContent(case_id=case.id, content_type="optical_scan",
                                        content={"dimensions": int(mode_key[0]), "configuration": scan, "scan": result,
                                                 "project_revision_id": project["revision_id"]}))
                db.flush()
                write_package(db, case, folder / "project.beamweft", Principal("agent-toolkit", "user"),
                              opening_revision_id=project["revision_id"])
        finally:
            if _context is None:
                engine.dispose()
        artifacts = {"project": "project.beamweft", "scan": "scan.json", "result": "result.json"}
        scan_svg = render_scan_1d(scan, result) if mode_key == "1d" else render_scan_2d(scan, result)
        if scan_svg:
            (folder / "scan.svg").write_text(scan_svg, encoding="utf-8")
            artifacts["plot"] = "scan.svg"
        folder.rename(destination)
    return _json_clean({
        "run_id": run_id, "toolkit_version": TOOLKIT_VERSION, "engine_version": APP_VERSION,
        "mode": mode_key,
        "result": _compact_inline(result),
        "artifacts": {role: str(destination / filename) for role, filename in artifacts.items()},
    })


def _set_nested(mapping, dot_path, value):
    parts = [p for p in str(dot_path).split(".") if p]
    cur = mapping
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def execute_study(method, inputs, output=None, local_files=None, *, _context=None):
    _require_toolkit_license()
    reg = study_registry()
    if method not in reg:
        close = [name for name in sorted(reg) if str(method).casefold() in name.casefold()][:10]
        raise ValueError(f"Unknown study method '{method}'. Use beamweft_catalog to list methods. Close matches: {close}")
    study, provider = reg[method]
    payload = dict(inputs or {})
    root = _run_root(output)
    run_id = uuid4().hex
    destination = root / f"study-{method}-{run_id}"
    with TemporaryDirectory(dir=root, prefix=".beamweft-") as stage:
        folder = Path(stage) / "run"
        folder.mkdir()
        engine, case_id = _case_session(_context, f"{study.title} ({method})", "custom")
        try:
            with Session(engine) as session:
                case = session.get(ExperimentCase, case_id)
                if local_files:
                    for field_path, raw_path in local_files.items():
                        src = Path(raw_path).expanduser().resolve()
                        if not src.is_file():
                            raise ValueError(f"Local file not found for '{field_path}': {src}")
                        digest = hashlib.sha256(src.read_bytes()).hexdigest()
                        mime = mimetypes.guess_type(src.name)[0] or "application/octet-stream"
                        att = Attachment(case_id=case.id, filename=src.name, relative_path=src.name,
                                         filepath=str(src), file_type=mime, content_hash=digest)
                        session.add(att)
                        session.flush()
                        _set_nested(payload, field_path, {"attachment_id": att.id, "sha256": digest})
                session.commit()
                case_id = case.id
            result = run_study(engine, case_id, study, provider, payload)
            with Session(engine) as session:
                case = session.get(ExperimentCase, case_id)
                write_package(session, case, folder / "project.beamweft", Principal("agent-toolkit", "user"),
                              opening_study_id=result["study_record"]["id"])
        finally:
            if _context is None:
                engine.dispose()
        save_json(payload, folder / "inputs.json")
        save_json(result, folder / "result.json")
        artifacts = {"project": "project.beamweft", "inputs": "inputs.json", "result": "result.json"}
        chart = render_study_chart(study.title, study, result)
        if chart:
            (folder / "chart.svg").write_text(chart, encoding="utf-8")
            artifacts["chart"] = "chart.svg"
        rendered_2d = render_intensity_2d(result, study=study, title=study.title)
        if rendered_2d:
            svg_2d, png_2d = rendered_2d
            (folder / "intensity.svg").write_text(svg_2d, encoding="utf-8")
            (folder / "intensity.png").write_bytes(png_2d)
            artifacts["intensity_svg"] = "intensity.svg"
            artifacts["intensity_png"] = "intensity.png"
        folder.rename(destination)

    return _json_clean({
        "run_id": run_id,
        "toolkit_version": TOOLKIT_VERSION,
        "engine_version": APP_VERSION,
        "method": method,
        "version": study.version,
        "title": study.title,
        "status": result.get("status", "completed"),
        "summary": result.get("summary"),
        "result": _compact_inline(result, max_list=60),
        "artifacts": {role: str(destination / filename) for role, filename in artifacts.items()},
    })


def execute_chain(graph, output=None, *, _context=None):
    _require_toolkit_license()
    reg = study_registry()
    if _is_bundle(graph):
        return _replay_bundle(graph, output, "chain")
    graph = _load_json_arg(graph, "chain")
    if "stages" in graph:
        from app.workbench.chain_builder import compile_laser_chain
        graph = compile_laser_chain(graph)
    submission = ChainSubmission.model_validate({"graph": graph})
    root = _run_root(output)
    run_id = uuid4().hex
    destination = root / f"chain-{run_id}"
    receiver_files = {}
    receiver_payloads = []
    with TemporaryDirectory(dir=root, prefix=".beamweft-") as stage:
        folder = Path(stage) / "run"
        folder.mkdir()
        engine, case_id = _case_session(_context, submission.graph.title, "custom")
        try:
            with Session(engine) as session:
                saved_chain = save_chain(session, case_id, submission, registry=reg)
                chain_id = saved_chain["id"]
            chain_run = run_chain(engine, case_id, chain_id, reg)
            with Session(engine) as session:
                spatial = chain_run.get("spatial") or {}
                for row in spatial.get("receivers", []):
                    uid = row.get("uid")
                    if not uid:
                        continue
                    try:
                        data = receiver_intensity(session, case_id, chain_id, chain_run["id"], uid)
                    except Exception:
                        continue
                    receiver_payloads.append(data)
                    fname = f"receiver-{uid}.json"
                    save_json(data, folder / fname)
                    receiver_files[f"receiver_{uid}"] = fname
                    rendered_2d = render_intensity_2d(data, title=f"Receiver {uid}")
                    if rendered_2d:
                        svg_2d, png_2d = rendered_2d
                        (folder / f"receiver-{uid}.svg").write_text(svg_2d, encoding="utf-8")
                        (folder / f"receiver-{uid}.png").write_bytes(png_2d)
                        receiver_files[f"receiver_{uid}_svg"] = f"receiver-{uid}.svg"
                        receiver_files[f"receiver_{uid}_png"] = f"receiver-{uid}.png"
                case = session.get(ExperimentCase, case_id)
                write_package(session, case, folder / "project.beamweft", Principal("agent-toolkit", "user"),
                              opening_chain_id=chain_id)
        finally:
            if _context is None:
                engine.dispose()
        save_json(saved_chain["graph"], folder / "chain.json")
        save_json(chain_run, folder / "run.json")
        artifacts = {"project": "project.beamweft", "chain": "chain.json", "run": "run.json", **receiver_files}
        chain_svg = render_chain_layout(saved_chain["graph"], chain_run)
        if chain_svg:
            (folder / "chain_layout.svg").write_text(chain_svg, encoding="utf-8")
            artifacts["chain_layout"] = "chain_layout.svg"
        chain_prof = render_chain_profile(saved_chain["graph"], chain_run)
        if chain_prof:
            (folder / "chain_profile.svg").write_text(chain_prof, encoding="utf-8")
            artifacts["chain_profile"] = "chain_profile.svg"
        chain_ov = render_chain_overview_png(saved_chain["graph"], chain_run, receiver_payloads, theme="dark")
        if chain_ov:
            (folder / "chain_overview.png").write_bytes(chain_ov)
            artifacts["chain_overview"] = "chain_overview.png"
        folder.rename(destination)

    nodes_summary = []
    for step in chain_run.get("nodes", []):
        entry = {k: step[k] for k in ("uid", "status", "model_status", "summary", "message", "warnings", "blocked_by") if k in step}
        entry["issues"] = step.get("issues") or []
        if "outputs" in step:
            entry["scalar_outputs"] = {
                port: info["value"] for port, info in step["outputs"].items()
                if isinstance(info, dict) and "value" in info and (not isinstance(info["value"], (list, dict))
                   or isinstance(info["value"], list) and len(info["value"]) == 2
                   and all(type(x) in (float, int) for x in info["value"]))
            }
        nodes_summary.append(entry)
    return _json_clean({
        "run_id": run_id,
        "toolkit_version": TOOLKIT_VERSION,
        "engine_version": APP_VERSION,
        "title": submission.graph.title,
        "status": chain_run.get("status"),
        "incomplete_endpoints": chain_run.get("incomplete_endpoints", []),
        "warnings": chain_run.get("warnings", []),
        "nodes": nodes_summary,
        "spatial": _compact_inline(chain_run.get("spatial"), max_list=20) if chain_run.get("spatial") else None,
        "artifacts": {role: str(destination / filename) for role, filename in artifacts.items()},
    })


def render_artifacts(source, kind="auto", theme="light", title=None, output=None):
    """Re-render optical schematics, profiles, scans, study charts or 2D intensity heatmaps from saved run artifacts."""
    src = Path(source).expanduser().resolve()
    if not src.exists():
        raise ValueError(f"Source path not found: {src}")
    theme_key = str(theme or "light").strip().lower()
    if theme_key not in {"light", "dark"}:
        raise ValueError("Theme must be 'light' or 'dark'.")
    kind_key = str(kind or "auto").strip().lower()
    valid_kinds = {"auto", "layout", "profile", "overview", "scan", "study_chart", "intensity_2d", "chain_layout", "chain_profile", "chain_overview"}
    if kind_key not in valid_kinds:
        raise ValueError(f"Unknown render kind '{kind}'. Choose one of: {sorted(valid_kinds)}")

    base_dir = src if src.is_dir() else src.parent
    out_dir = Path(output).expanduser().resolve() if output else (base_dir / f"figures-{theme_key}")
    out_dir.mkdir(parents=True, exist_ok=True)
    written = {}

    def read_if(name):
        p = base_dir / name
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() else None

    run_manifest_names = {"model.json", "result.json", "scan.json", "chain.json", "run.json"}
    if src.is_file() and src.name not in run_manifest_names:
        data = json.loads(src.read_text(encoding="utf-8-sig"))
        stem = src.stem
        if kind_key in {"auto", "intensity_2d"}:
            rendered = render_intensity_2d(data, title=title or stem, theme=theme_key)
            if rendered:
                svg_txt, png_bytes = rendered
                (out_dir / f"{stem}.svg").write_text(svg_txt, encoding="utf-8")
                (out_dir / f"{stem}.png").write_bytes(png_bytes)
                written[f"{stem}_svg"] = str(out_dir / f"{stem}.svg")
                written[f"{stem}_png"] = str(out_dir / f"{stem}.png")
        if not written and kind_key in {"auto", "profile"} and isinstance(data, dict) and "planes" in data:
            svg_txt = render_profile(title or stem, data, theme=theme_key)
            if svg_txt:
                (out_dir / f"{stem}_profile.svg").write_text(svg_txt, encoding="utf-8")
                written["profile"] = str(out_dir / f"{stem}_profile.svg")
        if not written:
            raise ValueError(f"No renderable BeamWeft dataset found in {src} for kind='{kind_key}'.")
        return {"source": str(src), "kind": kind_key, "theme": theme_key, "artifacts": written}

    model = read_if("model.json")
    result = read_if("result.json")
    scan = read_if("scan.json")
    chain = read_if("chain.json")
    run = read_if("run.json")

    if model and result:
        if kind_key in {"auto", "layout"}:
            svg_txt = render_optical_layout(model, result, theme=theme_key, title=title)
            if svg_txt:
                (out_dir / "layout.svg").write_text(svg_txt, encoding="utf-8")
                written["layout"] = str(out_dir / "layout.svg")
        if kind_key in {"auto", "profile"}:
            svg_txt = render_profile(title or model.get("title") or "Beam Profile", result, theme=theme_key)
            if svg_txt:
                (out_dir / "profile.svg").write_text(svg_txt, encoding="utf-8")
                written["profile"] = str(out_dir / "profile.svg")
        if kind_key in {"auto", "overview"}:
            png = render_overview_png(model, result, theme=theme_key, title=title or model.get("title"))
            if png:
                (out_dir / "overview.png").write_bytes(png)
                written["overview"] = str(out_dir / "overview.png")

    if scan and result and kind_key in {"auto", "scan"}:
        svg_txt = render_scan_2d(scan, result, theme=theme_key, title=title) if "maps" in result else render_scan_1d(scan, result, theme=theme_key, title=title)
        if svg_txt:
            (out_dir / "scan.svg").write_text(svg_txt, encoding="utf-8")
            written["scan"] = str(out_dir / "scan.svg")

    if result and not model and not scan:
        method = ((result.get("study_record") or {}).get("name"))
        study = study_registry().get(method, (None, None))[0] if method else None
        if kind_key in {"auto", "study_chart"} and study is not None:
            svg_txt = render_study_chart(title or study.title, study, result, theme=theme_key)
            if svg_txt:
                (out_dir / "chart.svg").write_text(svg_txt, encoding="utf-8")
                written["chart"] = str(out_dir / "chart.svg")
        if kind_key in {"auto", "intensity_2d"}:
            rendered = render_intensity_2d(result, study=study, title=title or (study.title if study else None), theme=theme_key)
            if rendered:
                svg_txt, png_bytes = rendered
                (out_dir / "intensity.svg").write_text(svg_txt, encoding="utf-8")
                (out_dir / "intensity.png").write_bytes(png_bytes)
                written["intensity_svg"] = str(out_dir / "intensity.svg")
                written["intensity_png"] = str(out_dir / "intensity.png")

    if chain and run:
        if kind_key in {"auto", "chain_layout"}:
            svg_txt = render_chain_layout(chain, run, theme=theme_key, title=title)
            if svg_txt:
                (out_dir / "chain_layout.svg").write_text(svg_txt, encoding="utf-8")
                written["chain_layout"] = str(out_dir / "chain_layout.svg")
        if kind_key in {"auto", "chain_profile"}:
            svg_txt = render_chain_profile(chain, run, theme=theme_key, title=title)
            if svg_txt:
                (out_dir / "chain_profile.svg").write_text(svg_txt, encoding="utf-8")
                written["chain_profile"] = str(out_dir / "chain_profile.svg")
        if kind_key in {"auto", "chain_overview"}:
            recs = [json.loads(rf.read_text(encoding="utf-8-sig")) for rf in sorted(base_dir.glob("receiver-*.json"))]
            png = render_chain_overview_png(chain, run, recs, theme=theme_key, title=title)
            if png:
                (out_dir / "chain_overview.png").write_bytes(png)
                written["chain_overview"] = str(out_dir / "chain_overview.png")
        if kind_key in {"auto", "intensity_2d"}:
            for rec_file in sorted(base_dir.glob("receiver-*.json")):
                rec_data = json.loads(rec_file.read_text(encoding="utf-8-sig"))
                rendered = render_intensity_2d(rec_data, title=title or rec_file.stem, theme=theme_key)
                if rendered:
                    svg_txt, png_bytes = rendered
                    (out_dir / f"{rec_file.stem}.svg").write_text(svg_txt, encoding="utf-8")
                    (out_dir / f"{rec_file.stem}.png").write_bytes(png_bytes)
                    written[f"{rec_file.stem}_svg"] = str(out_dir / f"{rec_file.stem}.svg")
                    written[f"{rec_file.stem}_png"] = str(out_dir / f"{rec_file.stem}.png")

    if not written:
        raise ValueError(f"No renderable figures produced from {src} for kind='{kind_key}'.")
    return {"source": str(src), "kind": kind_key, "theme": theme_key, "artifacts": written}


def run_example(output=None, template=None):
    if template:
        from app.workbench.chain_builder import chain_examples
        examples = chain_examples()
        if template == "list":
            return {"templates": list(examples)}
        if template not in examples:
            raise ValueError(f"Available templates: {', '.join(examples)}")
        return execute_chain(examples[template], output)
    return calculate(example_model(), output)


def serve():
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("BeamWeft Agent Toolkit")
    # FastMCP 1.x doesn't expose the protocol's version field in its constructor.
    server._mcp_server.version = TOOLKIT_VERSION

    @server.tool()
    def beamweft_capabilities(include_schema: bool = False) -> dict:
        """Discover BeamWeft's full scientific scope, available tools, study count, units and an example."""
        return capabilities(include_schema)

    @server.tool()
    def beamweft_catalog(category: str | None = None, query: str | None = None) -> dict:
        """List or search all registered deterministic BeamWeft physics studies (resonators, thermo-optics, Q-switch, amplifiers, SHG/SFG/Raman, coatings, Fresnel diffraction, data fitting)."""
        return catalog(category, query)

    @server.tool()
    def beamweft_schema(target: str) -> dict:
        """Fetch exact JSON Schema, units and scope for any study method name, or 'optical_project', 'optical_scan_1d', 'optical_scan_2d', 'system_chain'."""
        return describe_schema(target)

    @server.tool()
    def beamweft_materials(material: str | None = None, wavelength_nm: float | None = None, temperature_c: float = 20.) -> dict:
        """List built-in optical dispersion materials or compute complex refractive index n, k and validity bounds at wavelength_nm."""
        return query_materials(material, wavelength_nm, temperature_c)

    @server.tool()
    def beamweft_license_status() -> dict:
        """Read local toolkit entitlement and device request. Works before purchase and offline."""
        return entitlement()

    server.tool()(beamweft_inspect_package)

    @server.tool()
    def beamweft_license_activate(certificate: str) -> dict:
        """Activate this device using a signed certificate file or JSON certificate text."""
        return activate(certificate)

    @server.tool()
    def beamweft_example(output: str | None = None, template: str | None = None) -> dict:
        """Run the built-in Gaussian lens reference calculation and export project.beamweft, profile.svg and result.json."""
        return run_example(output, template)

    @server.tool()
    def beamweft_run(model: dict | str, output: str | None = None) -> dict:
        """Evaluate an OpticalProject (single-pass, standing-wave or ring cavity, incident paths, observation planes, port network) and export project.beamweft + profile.svg."""
        return calculate(model, output)

    @server.tool()
    def beamweft_scan(scan: dict | str, mode: str = "1d", output: str | None = None, scan_options: dict | None = None) -> dict:
        """Run a 1D ('1d') or 2D ('2d') paraxial parameter scan (stability windows, spot radius / waist maps) on an OpticalSystem."""
        return run_scan(scan, mode, output, scan_options)

    @server.tool()
    def beamweft_study(method: str, inputs: dict, output: str | None = None, local_files: dict[str, str] | None = None) -> dict:
        """Run any of BeamWeft's 51 registered deterministic physics studies by method name. Optional local_files maps input field paths to local file paths for image/file studies."""
        return execute_study(method, inputs, output, local_files)

    @server.tool()
    def beamweft_chain(graph: dict | str, output: str | None = None) -> dict:
        """Run a full multi-section SystemChain (LayoutNodes + StudyNodes + ChainEdges + PhysicalLinks + 2D spatial snapshots) and export an editable project.beamweft + layout/profile/receiver figures."""
        return execute_chain(graph, output)

    @server.tool()
    def beamweft_render(source: str, kind: str = "auto", theme: str = "light",
                        title: str | None = None, output: str | None = None) -> dict:
        """Render or re-render publication SVG/PNG figures (layout, profile, overview = report-ready PNG of layout + zoomed w(z), scan, study_chart, intensity_2d, chain_layout, chain_profile) from any saved run directory or JSON artifact in light or dark theme."""
        return render_artifacts(source, kind, theme, title, output)

    server.run(transport="stdio")


def _parse_kv_files(pairs):
    if not pairs:
        return None
    mapping = {}
    for item in pairs:
        if "=" not in item:
            raise ValueError(f"--file expects KEY=PATH, got '{item}'")
        key, path = item.split("=", 1)
        mapping[key.strip()] = path.strip()
    return mapping


def beamweft_inspect_package(package: str, extract_to: str | None = None) -> dict:
    """Read native documents through the same integrity-checked importer as the desktop."""
    path = Path(package).expanduser().resolve()
    with TemporaryDirectory(prefix="beamweft-inspect-") as temp:
        with path.open("rb") as stream:
            folder, marker = open_stream(stream, Path(temp), hashlib.file_digest(stream, "sha256").hexdigest())
        engine = create_engine(URL.create("sqlite", database=str(database_path(folder))))
        try:
            with Session(engine) as db:
                from app.case_package import record
                case = db.get(ExperimentCase, marker["case_id"])
                output = {"case": _json_clean(json.loads(json.dumps(record(case), default=str))),
                          "optical_projects": [], "system_chains": [], "scientific_studies": [],
                          "attachments": [], "scans": [], "extracted": {}}
                for row in db.query(GeneratedContent).filter_by(case_id=case.id).order_by(GeneratedContent.id):
                    data = row.content or {}
                    if row.content_type in {"optical_project", "optical_snapshot"} and "project" in data:
                        output["optical_projects"].append({"id": row.id, "project": data["project"],
                            "kind": row.content_type, "generated_at": row.generated_at.isoformat() if row.generated_at else None,
                            "change_note": data.get("change_note")})
                    elif row.content_type == "system_chain":
                        output["system_chains"].append({"id": row.id, "graph": data["graph"]})
                    elif row.content_type == "scientific_study":
                        result = data.get("output") or {}
                        output["scientific_studies"].append({"id": row.id, "method": data["definition"]["name"],
                            "summary": result.get("summary", data.get("summary")), "status": result.get("status", "completed")})
                    elif row.content_type == "optical_scan":
                        output["scans"].append({"id": row.id, "mode": f"{data.get('dimensions', 2)}d",
                                                "scan": data.get("configuration")})
                dest = Path(extract_to).expanduser().resolve() if extract_to else None
                if dest:
                    dest.mkdir(exist_ok=True, parents=True)
                    for group, key, name in (("optical_projects", "project", "project.json"), ("system_chains", "graph", "chain.json")):
                        if output[group]:
                            target = dest / name
                            if target.is_symlink():
                                raise ValueError(f"Output file is a symbolic link: {name}")
                            save_json(output[group][-1][key], target)
                            output["extracted"][key] = str(target)
                case_files = db.query(Attachment).filter_by(case_id=case.id).order_by(Attachment.id)
                module_files = db.query(CaseModuleFile).join(CaseModule).filter(CaseModule.case_id == case.id).order_by(CaseModuleFile.id)
                for item in (*case_files, *module_files):
                    group = "module_files" if isinstance(item, CaseModuleFile) else "attachments"
                    entry = {"id": item.id, "filename": item.filename, "sha256": item.content_hash,
                             "relative_path": getattr(item, "relative_path", None), "kind": group}
                    if group == "module_files":
                        entry["module_id"] = item.module_id
                    if dest:
                        # Native documents may carry duplicate filenames and arbitrary relative paths.
                        target = dest / group / str(item.id) / Path(item.filepath).name
                        if not target.resolve().is_relative_to(dest):
                            raise ValueError("Invalid attachment destination")
                        target.parent.mkdir(exist_ok=True, parents=True)
                        shutil.copyfile(item.filepath, target)
                        entry["extracted_path"] = str(target)
                    output["attachments"].append(entry)
                return output
        finally:
            engine.dispose()


def _load_json_arg(path_or_dash, kind=None):
    if isinstance(path_or_dash, dict):
        return path_or_dash
    if str(path_or_dash) == "-":
        return json.loads(sys.stdin.read())
    path = Path(path_or_dash).expanduser()
    if path.suffix.lower() == ".beamweft":
        info = beamweft_inspect_package(path)
        if kind == "chain" and info["system_chains"]:
            return info["system_chains"][-1]["graph"]
        if kind and kind.startswith("scan_"):
            for row in reversed(info["scans"]):
                if row.get("scan") and row.get("mode") == kind[5:]:
                    return row["scan"]
            raise ValueError("工程未保存该维度的扫描轴。请提供扫描范围及参数。")
        if kind in {None, "project"} and info["optical_projects"]:
            return info["optical_projects"][-1]["project"]
        raise ValueError(f"工程中没有可执行的 {kind} 记录。")
    return json.loads(path.read_text(encoding="utf-8-sig"))



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"BeamWeft Agent Toolkit {TOOLKIT_VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("mcp", help="Serve local MCP tools over stdio")
    commands.add_parser("capabilities", help="Print scientific scope and example").add_argument("--schema", action="store_true")
    cat = commands.add_parser("catalog", help="List or search all 51 deterministic physics studies")
    cat.add_argument("--category", default=None)
    cat.add_argument("--query", default=None)
    sch = commands.add_parser("schema", help="Print JSON Schema for a study or builtin contract")
    sch.add_argument("target")
    mat = commands.add_parser("materials", help="List built-in materials or evaluate index at wavelength_nm")
    mat.add_argument("material", nargs="?", default=None)
    mat.add_argument("--temperature-c", type=float, default=20.)
    mat.add_argument("--wavelength", type=float, default=None, dest="wavelength_nm")
    license_cmd = commands.add_parser("license", help="View device request or import an offline license")
    licensing = license_cmd.add_subparsers(dest="license_command", required=True)
    licensing.add_parser("status", help="Display this device request and toolkit entitlement")
    licensing.add_parser("activate", help="Import a signed toolkit or bundle license").add_argument("file", type=Path)
    ex = commands.add_parser("example", help="Compute a built-in reference model")
    ex.add_argument("--output", type=Path)
    ex.add_argument("--template", help="Named chain template, or list")
    inspect = commands.add_parser("inspect-package", help="Read a BeamWeft document")
    inspect.add_argument("package")
    inspect.add_argument("--extract-to", type=Path)
    run = commands.add_parser("run", help="Compute an OpticalProject JSON")
    run.add_argument("model")
    run.add_argument("--output", type=Path)
    sc = commands.add_parser("scan", help="Compute a 1D or 2D OpticalScan JSON")
    sc.add_argument("scan")
    sc.add_argument("--mode", choices=("1d", "2d"), default="1d")
    sc.add_argument("--output", type=Path)
    sc.add_argument("--axes", help="Scan axes JSON to use with a .beamweft document")
    st = commands.add_parser("study", help="Run any registered deterministic BeamWeft study")
    st.add_argument("method")
    st.add_argument("inputs")
    st.add_argument("--file", action="append", default=[], dest="files", help="Bind local file: FIELD=PATH")
    st.add_argument("--output", type=Path)
    ch = commands.add_parser("chain", help="Run a multi-section SystemChain JSON")
    ch.add_argument("graph")
    ch.add_argument("--output", type=Path)
    rn = commands.add_parser("render", help="Render SVG/PNG optical figures from a saved run directory or JSON artifact")
    rn.add_argument("source", type=Path)
    rn.add_argument("--kind", default="auto", choices=("auto", "layout", "profile", "overview", "scan", "study_chart", "intensity_2d", "chain_layout", "chain_profile", "chain_overview"))
    rn.add_argument("--theme", default="light", choices=("light", "dark"))
    rn.add_argument("--title", default=None)
    rn.add_argument("--output", type=Path)
    aliases = {"--inspect-package": ["inspect-package"], "--activate": ["license", "activate"],
               "--license-status": ["license", "status"]}
    argv = sys.argv[1:]
    args = parser.parse_args(aliases.get(argv[0], [argv[0]]) + argv[1:] if argv else argv)
    if args.command == "mcp":
        serve()
        return 0
    try:
        if args.command == "license":
            value = entitlement() if args.license_command == "status" else activate(args.file)
        elif args.command == "capabilities":
            value = capabilities(args.schema)
        elif args.command == "catalog":
            value = catalog(args.category, args.query)
        elif args.command == "schema":
            value = describe_schema(args.target)
        elif args.command == "materials":
            value = query_materials(args.material, args.wavelength_nm, args.temperature_c)
        elif args.command == "example":
            value = run_example(args.output, args.template)
        elif args.command == "inspect-package":
            value = beamweft_inspect_package(args.package, args.extract_to)
        elif args.command == "run":
            value = calculate(args.model, args.output)
        elif args.command == "scan":
            value = run_scan(args.scan, args.mode, args.output, _load_json_arg(args.axes) if args.axes else None)
        elif args.command == "study":
            value = execute_study(args.method, _load_json_arg(args.inputs), args.output, _parse_kv_files(args.files))
        elif args.command == "chain":
            value = execute_chain(args.graph, args.output)
        elif args.command == "render":
            value = render_artifacts(args.source, args.kind, args.theme, args.title, args.output)
        else:
            raise ValueError(f"Unsupported command: {args.command}")
        print(json.dumps(_json_clean(value), ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as exc:
        recovery = (activation_help() if args.command == "license" or isinstance(exc, LicenseError) else
                    "Inspect the error and use `catalog` / `schema <target>` to verify exact field names and units.")
        print(json.dumps({"error": str(exc), "error_type": type(exc).__name__, "recovery": recovery},
                         ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
