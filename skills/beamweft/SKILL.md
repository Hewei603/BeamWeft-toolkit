---
name: beamweft
description: >-
  Deterministic optical and laser-system simulation toolkit (BeamWeft). Activate whenever
  a task involves laser resonators, Gaussian beam propagation, thermal lensing, active
  Q-switching, pulse amplification, SHG/SFG/Raman frequency conversion, crystal phase
  matching, thin-film TMM coatings, Fresnel scalar diffraction, caustic/M² or beam-image
  analysis, or end-to-end laser system design from user files.
---

# BeamWeft Optical Simulation Toolkit

You have direct access to BeamWeft's deterministic physics engine — **64+ registered optical solvers**,
paraxial ABCD layouts & scans, offline Sellmeier dispersion, and full multi-section
`SystemChain` execution with `.beamweft` project export.

There is **no rigid script** — inspect whatever files, specs, images, or CSVs the user gives
you and choose the right deterministic BeamWeft solver directly. **Always prefer BeamWeft's
built-in solvers** (including direct CSV reading, matrix sweeps, and overlay rendering) over
hand-written Python glue scripts so unit conversions, CSV headers, and physics invariants stay
audited.

## Quick Routing Table (Task → Preferred Entry)

| Task | Preferred Tool / Method | Key Fields & Unit Traps |
|---|---|---|
| Single-pass beam or cold cavity stability/mode | `beamweft_run` (`run`) | `system: {mode, wavelength_nm, elements}` (lengths in **mm**) |
| 1D / 2D cavity parameter scan | `beamweft_scan` (`scan --mode 1d\|2d`) | `system`, `element_index`, `parameter`, `start/stop/count` |
| End-pumped thermal cavity (CW / Q-switch), **intracavity probes & hard-aperture mode selection** | `beamweft_study("coupled_laser_scan")` | **Always set `operation` (`"cw"`\|`"active_q"`\|`"passive_q"`)**; use **`medium_preset`** (e.g. `"Nd:YVO4 (a-cut, 1 at%, π)"`, `"Nd:YAG"`, `"Nd:YLF"`, `"Yb:YAG"`, `"Ti:Sapphire"`) — written back to `result["medium_preset"]` & `resolved_material`; pass **`probe_positions_mm: [155]`** for Gaussian hot-cavity `w_t/w_s`, circulating power and spatial peak irradiance (cycle averages under Q switching), **`d90_encircled_um`** (90% encircled energy) AND **`d_90pct_peak_um`** (width at 90% peak irradiance, SP2 convention); pass **`intracavity_apertures: [{z_mm, diameter_mm, name}]`** for hot-mode M² and Fox–Li diffraction losses (power feedback is opt-in); fractions `0–1`, radii in **mm** |
| Thermal cavity on custom multi-element layout | `beamweft_study("scan_saved_thermal_cavity")` | `layout`, `gain_uid`, `conditions` (supports `medium_preset`, `probe_positions_mm`, and `intracavity_apertures`) |
| **Fiber-coupled pump lens imaging** (`core_diameter_um`, `NA`, `f1/f2` → crystal spot) | `beamweft_study("fiber_pump_imaging")` | `pump_wavelength_nm`, `core_diameter_um`, `fiber_na`, `source_z_mm`, `collimator_z_mm`, `collimator_f_mm`, `focus_lens_z_mm`, `focus_f_mm`, `crystal_front_mm`, `crystal_length_mm`, `pump_index` |
| Non-thermal CW / Q-switch rate equations | `cw_saturated_output` / `active_q_switch` / `passive_q_switch` | `medium_preset`, `pump_power_w`, `output_coupler_transmission` (`0–1`), `area_mm2` |
| Crystal refractive index / gain-medium card | `beamweft_materials` / `lookup_laser_medium` / `lookup_nonlinear_crystal` | `wavelength_nm`, `material` |
| Phase matching & SHG / SFG / DFG / Raman | `compute_phase_match` / `single_pass_{shg,sfg,dfg_opa,raman}` | `crystal`, `lambda1_nm`, `pm_type` (`"I"`\|`"II"`) |
| **1D / 2D parameter sweep over ANY study (e.g. 5×5 T_oc × loss matrix)** | **`beamweft_matrix` (`matrix <spec.json>`)** | `{method, base_inputs, axes: [{field, values}, ...], metrics: [...], x_label?, y_labels?}` → returns JSON matrix, Markdown tables, friendly axis labels, and multi-panel + per-metric SVG/PNG charts in **1 call** (`schema study_matrix`) |
| **Multi-stage laser chain (UV cascade, MOPA, CPA)** | **`beamweft_chain` (`chain`) using `stages` format** | Pass `{title, wavelength_nm, stages: [...]}` — call **`schema system_chain_simple` once** (its `minimal_example` is a runnable UV cascade, oscillator channel is `"fundamental"`), edit to match specs, then run **`chain <file.json>`** directly |
| **Cold or hot-cavity mirror tilt / decenter misalignment** | **`beamweft_study("analyze_cavity_misalignment")`** | For hot-cavity misalignment, **omit `system` and pass `thermal_cavity: {...}` directly** (auto-solves hot thermal lens; mirror uids are `"hr"` & `"oc"`, see `schema analyze_cavity_misalignment` → `thermal_cavity_example`); `errors: [{uid, tilt_t_mrad \| tilt_t_urad}]`; `probe_positions_mm: [0, 150]` |
| Thin-film TMM coating R/T | `beamweft_study("compute_coating")` | `config: {mode: "exact_stack", query_wavelengths_nm, stack}` |
| **Power threshold/slope or M² caustic (from CSV or arrays)** | **`fit_power_curve`** / `fit_beam_caustic` / `measure_image_moments` | Always call BeamWeft (`study fit_power_curve inputs.json`) with **`{"data_file": "<path.csv>", "pump_basis": "incident"}`** — auto-skips `index` col & converts `_mW`/`_um`; **never write Python CSV/fitting scripts** |
| **Simulation vs measured CSV overlay + RMSE / R² / ratio** | **`beamweft_render` (`render <run_dir\|output_dir\|result.json> --kind overlay --measured-csv <csv>`)** | Auto-descends into unique `study-*`/`run-*` subfolder and accepts either folder or direct `result.json` (with shorthand `sim_x="pump_w", sim_y="output_w"`). Also supports `kind="layout"` on `coupled_laser_scan` / `fiber_pump_imaging` runs! |

**Fast discovery & CLI discipline**:
- When the routing table above already names the tool/method, **call `schema <target>` directly (at most 1–2 schema calls)** — skip redundant `catalog` searches and skip `--full`.
- **On Windows/PowerShell CLI, always write inputs to a `.json` file (e.g. `inputs.json`) and pass the file path** — do NOT pass inline JSON strings on the command line (PowerShell strips inner quotes).
- Wait for a running command to finish before re-running it; use `read_file` (never `python -c`) to inspect CSVs or saved JSON outputs. Always double-check all user-specified numbers (e.g. `roundtrip_passive_loss` 1% = `0.01`, not copied defaults) and inspect `defaults_used` / `warnings`.

## Tools (MCP & CLI Parity)

When the `beamweft` MCP server is connected, call tools directly. In terminal-only sessions
(or before an MCP reload), run the exact same commands via the local CLI launcher:
`python <launcher> <command> ...` (installed default:
`%LOCALAPPDATA%\BeamWeft\AgentToolkit\launch.py`, or from source:
`<workbench>\backend\.venv\Scripts\python.exe <toolkit>\runtime\beamweft.py`).

| MCP Tool | CLI Equivalent | Purpose |
|---|---|---|
| `beamweft_capabilities` | `capabilities [--schema]` | Toolkit/engine version, tool list, study count, units (`mm`, `nm`, `W`, `J`, `deg`) |
| `beamweft_catalog` | `catalog [--category C] [--query Q]` | Browse or search all registered deterministic physics studies by category or keyword |
| `beamweft_schema` | `schema <target> [--full]` | Compact field list, units, defaults & runnable `minimal_example` for any study or `optical_project`, `optical_scan_1d`, `optical_scan_2d`, `system_chain`, `system_chain_simple` |
| `beamweft_materials` | `materials [name] [--wavelength NM]` | List built-in dispersion materials or compute `n`, `k`, `in_range`, and provenance |
| `beamweft_run` | `run <model.json\|-> [--output DIR]` | Solve `OpticalProject` (single-pass, standing-wave, ring, incident paths, observation planes, port network); auto-exports `layout.svg`, `profile.svg`, `overview.png`, and `project.beamweft` |
| `beamweft_scan` | `scan <scan.json\|-> [--mode 1d\|2d]` | 1D or 2D parameter sweep over any element parameter; auto-exports `scan.svg` |
| `beamweft_study` | `study <method> [inputs.json\|'{...}'\|-] [--file K=P]` | Execute any registered study; accepts file path or inline JSON string; auto-exports `chart.svg`, `intensity.svg`/`intensity.png`, and `project.beamweft` |
| `beamweft_matrix` | `matrix <spec.json\|'{...}'\|-> [--output DIR]` | 1D or 2D parameter grid sweep over any registered study; exports `matrix.json`, Markdown tables (`summary.md`), and `matrix_chart.svg`/`.png` |
| `beamweft_chain` | `chain <graph.json\|-> [--output DIR]` | Execute a multi-section laser chain using simplified `stages` format (`LaserChainSpec`, recommended) or full `SystemChain` DAG; exports `chain_layout.svg`, `chain_profile.svg`, `receiver-*.svg`/`.png`, and `project.beamweft` |
| `beamweft_render` | `render <run_dir\|json> [--kind K] [--measured-csv CSV] [--theme light\|dark]` | Render publication schematics, profiles, scans, study charts, heatmaps, or `--kind overlay --measured-csv CSV` (multi-curve + measured scatter with RMSE, R², mean_ratio) |
| `beamweft_example` | `example [--template NAME\|list] [--output DIR]` | Run built-in Gaussian lens reference or named chain templates (`uv_cascade`, `folded_cw`, `passive_q_mopa`, `active_q_raman`, `ppln_dfg`, `grating_cpa`) |
| `beamweft_inspect_package` | `--inspect-package FILE.beamweft [--extract-to DIR]` | Read revisions, chains, studies and attachments from a desktop or toolkit project |

## Essential Physics & Modeling Caveats

Keep these verified domain truths in mind when interpreting or combining solver outputs
(see [references/physics-boundaries.md](./references/physics-boundaries.md) for full details):

1. **Cold cavity ≠ lasing**: Paraxial ABCD stability (`|m| < 1`) and cold-cavity mode radii
   do not prove lasing threshold, output power, thermal stability, or real M². Use
   `coupled_laser_scan`, `scan_saved_thermal_cavity`, `cw_saturated_output`, or
   `active_q_switch` when gain/thermal/power conclusions are needed.
2. **Evidence & units discipline**: Keep measured values, datasheet/catalog figures, and
   explicit engineering assumptions clearly separated. Always report units, solver warnings,
   and whether convergence/conservation gates passed. Never invent missing measurements or
   treat an unconverged/partial run as converged.
3. **Key optical modeling conventions**:
   - Lengths are in **mm**, vacuum wavelengths in **nm**, mirror/lens radii in **mm**
     (concave mirror `R > 0`, convex `R < 0`, flat `null`).
   - Oblique mirror power, tilted thin and thick lenses, and refracting plates use separate
     tangential and sagittal matrices. The length of a tilted plate is measured along the
     internal chief ray. Set `brewster: true` to derive the angle from its refractive index.
   - The `substrate_n` field on a curved output mirror enables transmitted substrate power
     in the emitted field. The intracavity reflected wave uses the mirror curvature.
   - `standing_wave` `output` node in `analyze_system` is evaluated **after** M2 reflection
     (curvature `-R2`, spot radius `w` unchanged); hot-cavity spatial emission correctly uses
     the pre-reflection forward wavefront (`+R2`).
4. **Thermo-cavity & nonlinear boundaries**:
   - Saved-layout thermal solvers use the actual return paths to the two sides of the heated
     rod. Inspect both axis radii, the fixed-point residual, and the transverse-mode convergence.
   - Chain spatial conversion operates on the pulse-peak slice, including material walk-off.
     Use `ultrafast_pulse_propagation` for temporal walk-off, dispersion and pulse depletion.
   - Stimulated Raman solvers (`single_pass_raman` / cascade) require a positive coherent
     Stokes seed; zero seed produces zero Stokes (no spontaneous noise buildup modeled).
   - Check every `LayoutNode`'s own `model_status` in `beamweft_chain` output, not just the
     aggregate chain status.
5. **Artifacts**: Full untruncated arrays and 2D intensity grids are always saved to
   `result.json` / `run.json` / `receiver-*.json` under the returned `artifacts` paths, along
   with an editable `project.beamweft` the user can open directly in the BeamWeft GUI.
