"""Build a local installer from application source and explicitly selected package data."""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from runtime.source_checkout import engine_checkout


HERE = Path(__file__).resolve().parent

# Only deterministic physics, study, chain and native project serializer modules are distributable here.
# The UI, model providers, internal agent prompts and experiment directories stay out of the artifact.
RUNTIME_MODULES = {
    "app": (
        "__init__ agent_settings attachment_evidence attachment_files case_package commercial_license "
        "config database local_secrets license_edition native_document open_case run_ownership solver_receipt storage_paths study_api study_compat version"
    ),
    "app/auth": "__init__ security",
    "app/design": "__init__ assessment brief",
    "app/inventory": "__init__ crystals",
    "app/models": (
        "__init__ agent attachment audit case_module component_model experiment_case generated_content "
        "inventory knowledge user versioning"
    ),
    "app/physics": None,  # Distribute every deterministic solver module.
    "app/schemas": "__init__",
    "app/workbench": (
        "__init__ alignment_study assemblies authoring beam_holdout beam_predictions beam_source centroid_comparison centroid_state "
        "chain_adapters chain_builder chain_channels chain_graph chain_ports chain_spatial chain_spatial_raman component_origin component_selection "
        "contracts crystal_drive crystal_indices crystal_orientation device_laws focal_study forward_path gain_studies gain_medium "
        "grid_export grid_original image_study intensity_map laser_dynamics_studies laser_target_search layout_prefix "
        "map_comparison measurement_sources measurement_view medium_beam mode_overlap mounted_snapshots network "
        "nonlinear_power observation optics parameter_summary path_power profile_sampling project_outputs projects "
        "pulse_amplifier pulse_surface_load pump_imaging_study ray_source ray_study ray_tables resonator_devices resonant_conversion passive_q ultrafast sampled_field "
        "saved_thermal_cavity shared_media spatial_ports stage_spatial stage_waveforms standard_devices station_outputs stock_references "
        "stock_spacing studies study_categories study_layouts study_replay study_inputs table_inputs thermo_laser_study transverse_registration wave_state wave_study"
    ),
}


def package_files(engine_source=None):
    checkout = engine_checkout(HERE, engine_source)
    backend = checkout / "backend"
    if not (backend / "app" / "version.py").is_file() or not (checkout / "LICENSE").is_file():
        raise ValueError("A build requires a BeamWeft source checkout. Supply --engine-source PATH.")
    files = {
        "launch.py": HERE / "launch.py",
        "verify.py": HERE / "verify.py",
        "VERSION": HERE / "VERSION",
        "skills/beamweft/SKILL.md": HERE / "skills" / "beamweft" / "SKILL.md",
        "skills/beamweft/references/physics-boundaries.md": HERE / "skills" / "beamweft" / "references" / "physics-boundaries.md",
        "LICENSE": checkout / "LICENSE",
        "NOTICE": HERE / "NOTICE",
    }
    for filename in ("batch_tools.py", "beamweft.py", "profile_plot.py", "schema_helpers.py", "visualizer.py", "requirements.txt"):
        files["runtime/" + filename] = HERE / "runtime" / filename
    for folder, modules in RUNTIME_MODULES.items():
        module_names = modules.split() if modules is not None else sorted(p.stem for p in (backend / folder).glob("*.py"))
        for module in module_names:
            path = backend / folder / (module + ".py")
            if not path.is_file():
                raise ValueError(f"Expected deterministic engine module is missing: {path}")
            files["engine/" + path.relative_to(backend).as_posix()] = path
    for relative in ("app/workbench/element_catalog.json", "app/physics/data/materials.json", "app/physics/data/laser_media.json"):
        files["engine/" + relative] = backend / relative
    return files


def _default_public_key():
    for candidate in (HERE / "issuer-public.pem", HERE.parent / "docs" / "release" / "issuer-public.pem"):
        if candidate.is_file():
            return candidate
    return HERE / "issuer-public.pem"


def compiled_requirements(source):
    """Freeze the build interpreter's numerical pair in the stable-ABI payload only."""
    import sys
    from importlib import metadata
    from packaging.requirements import Requirement
    from packaging.specifiers import SpecifierSet

    versions = {}
    lines = source.read_bytes().splitlines(keepends=True)
    for i, raw in enumerate(lines):
        text = raw.decode("utf-8").partition("#")[0].strip()
        if not text:
            continue
        req = Requirement(text)
        name = req.name.lower()
        if name not in {"numpy", "scipy"}:
            continue
        if name in versions or req.marker or req.url or req.extras:
            raise ValueError(f"Expected one unconditional {name} requirement for native delivery")
        dist = metadata.distribution(name)
        version = dist.version
        if not req.specifier.contains(version, prereleases=False):
            raise ValueError(f"Build dependency {name}=={version} does not satisfy {req}")
        supported = dist.metadata.get("Requires-Python")
        # The installer and Py_LIMITED_API promise CPython 3.11+, independent of the build interpreter.
        if not supported or not all(SpecifierSet(supported).contains(f"3.{minor}.0")
                                    for minor in range(11, sys.version_info.minor + 1)):
            raise ValueError(f"{name}=={version} must support Python 3.11 through the build release")
        versions[name] = version
        ending = raw[len(raw.rstrip(b"\r\n")):]
        lines[i] = f"{name}=={version}".encode("ascii") + ending
    if versions.keys() != {"numpy", "scipy"}:
        raise ValueError("Native delivery requires both numpy and scipy")
    for dependency in metadata.requires("scipy") or ():
        req = Requirement(dependency)
        if req.name.lower() == "numpy" and (not req.marker or req.marker.evaluate()):
            if not req.specifier.contains(versions["numpy"]):
                raise ValueError(f"Build NumPy {versions['numpy']} does not satisfy SciPy's {req}")
    return b"".join(lines)


def build_archive(output: Path, engine_source=None, public_key=None, *, compile_core=True) -> Path:
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    checkout = engine_checkout(HERE, engine_source)
    key = Path(public_key) if public_key else None
    if key is not None and not key.is_file():
        raise ValueError(f"Public verification key not found: {key}")
    members = {"__main__.py": HERE / "install.py"}
    members.update({"payload/" + name: path for name, path in package_files(checkout).items()})
    with tempfile.TemporaryDirectory(dir=output.parent) as temp, tempfile.TemporaryDirectory(prefix="bwn-") as native:
        if key is not None:
            edition = Path(temp) / "license_edition.py"
            subprocess.run([sys.executable, str(checkout / "backend/scripts/license_issuer.py"), "stage",
                            "--public-key", str(key.resolve()), "--output", str(edition)], check=True)
            members["payload/engine/app/license_edition.py"] = edition
        if compile_core:
            requirement = "payload/runtime/requirements.txt"
            locked = Path(temp) / "requirements.txt"
            locked.write_bytes(compiled_requirements(members[requirement]))
            members[requirement] = locked
            engine = Path(native) / "engine"
            for name, path in members.items():
                if name.startswith("payload/engine/"):
                    target = engine / name.removeprefix("payload/engine/")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
            subprocess.run([sys.executable, str(checkout / "backend/scripts/compile_core.py"), str(engine),
                            str(Path(native) / "build"), "--stable"], check=True)
            members = {k: v for k, v in members.items() if not k.startswith("payload/engine/")}
            members.update({"payload/engine/" + p.relative_to(engine).as_posix(): p for p in engine.rglob("*")
                            if p.is_file() and p.suffix in {".py", ".pyd", ".json"}})
        staged = Path(temp) / "installer.pyz"
        with zipfile.ZipFile(staged, "w") as archive:
            for name, source in sorted(members.items()):
                item = zipfile.ZipInfo(name)  # Fixed timestamps keep identical builds byte-identical.
                archive.writestr(item, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
        os.replace(staged, output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--engine-source", type=Path, help="BeamWeft source checkout for the shared optical engine")
    parser.add_argument("--public-key", type=Path, default=None, help="Optional Ed25519 public key for commercial builds; omit for open-source unlocked build")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compile-core", dest="compile_core", action="store_true", default=True)
    mode.add_argument("--pure-python", dest="compile_core", action="store_false", help="Local debug builds only")
    args = parser.parse_args()
    print(build_archive(args.output, args.engine_source, args.public_key, compile_core=args.compile_core))
