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

You have direct access to BeamWeft's deterministic physics engine — **51 verified solvers**,
paraxial ABCD layouts & scans, offline Sellmeier dispersion, and full multi-section
`SystemChain` execution with `.beamweft` project export.

There is **no prescribed workflow**. Inspect whatever files, specs, images, spreadsheets, or
notes the user gives you, decide autonomously which tools (if any) to call, iterate freely,
combine with your own analysis scripts or literature checks, and return whatever deliverable
best answers the user's goal.

## Tools (MCP & CLI Parity)

When the `beamweft` MCP server is connected, call tools directly. In terminal-only sessions
(or before an MCP reload), run the exact same commands via the local CLI launcher:
`python <launcher> <command> ...` (installed default:
`%LOCALAPPDATA%\BeamWeft\AgentToolkit\launch.py`, or from source:
`<workbench>\backend\.venv\Scripts\python.exe <toolkit>\runtime\beamweft.py`).

| MCP Tool | CLI Equivalent | Purpose |
|---|---|---|
| `beamweft_capabilities` | `capabilities [--schema]` | Toolkit/engine version, tool list, units (`mm`, `nm`, `W`, `J`, `deg`) |
| `beamweft_catalog` | `catalog [--category C] [--query Q]` | Browse or search all 51 deterministic physics studies by category or keyword |
| `beamweft_schema` | `schema <target>` | Fetch exact JSON Schema & units on demand for any study name, or `optical_project`, `optical_scan_1d`, `optical_scan_2d`, `system_chain` |
| `beamweft_materials` | `materials [name] [--wavelength NM]` | List built-in dispersion materials or compute `n`, `k`, `in_range`, and provenance |
| `beamweft_run` | `run <model.json\|-> [--output DIR]` | Solve `OpticalProject` (single-pass, standing-wave, ring, incident paths, observation planes, port network); auto-exports `layout.svg` (legible piecewise-compressed schematic, collision-free labels, dimension lines, µm waist callouts), `profile.svg` (auto-zoomed w(z) with z/w callouts + diameter axis), `overview.png` (report-ready PNG: schematic + enlarged w(z); needs optional matplotlib), and `project.beamweft` |
| `beamweft_scan` | `scan <scan.json\|-> [--mode 1d\|2d]` | 1D or 2D parameter sweep over any element parameter; auto-exports `scan.svg` (stability windows / spot curves / 2D stability map) |
| `beamweft_study` | `study <method> <inputs.json\|-> [--file K=P]` | Execute any of the 51 registered studies (thermo-resonator, Q-switch, Frantz–Nodvik, SHG/SFG/Raman, phase match, TMM coating, Fresnel wave propagation, ray bundles, caustic/power/image-moment fitting, surface fluence load); auto-exports `chart.svg`, `intensity.svg`/`intensity.png` (2D fields), and `project.beamweft` |
| `beamweft_chain` | `chain <graph.json\|-> [--output DIR]` | Execute a full multi-section `SystemChain` (`LayoutNode` + `StudyNode` + `ChainEdge` + `PhysicalLink` + 2D spatial snapshots & receiver intensity); auto-exports `chain_layout.svg`, `chain_profile.svg`, `receiver-*.svg`/`.png`, and workbench-editable `project.beamweft` |
| `beamweft_render` | `render <run_dir\|json> [--kind K] [--theme light\|dark]` | Re-render (`--kind overview` gives the one-page PNG for reports/WeChat) publication optical schematics, beam profiles, 1D/2D scan maps, study curves, or 2D intensity heatmaps from any saved run directory in `light` (paper) or `dark` (workbench/slides) theme with custom title |
| `beamweft_example` | `example [--output DIR]` | Quick synthetic Gaussian lens self-test |
| `beamweft_license_status` | `license status` | Check local toolkit entitlement and device code |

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
   - Oblique incidence `aoi_deg` applies T/S astigmatism on **mirrors only** (`-2/(R cos θ)`
     and `-2 cos θ / R`, matching reZonator 2). For tilted/Brewster plates or tilted lenses,
     use custom `matrix` ABCD (`matrix_t` / `matrix_s`).
   - Curved mirrors and thin lenses are air-equivalent zero-thickness surfaces (`-2/R`, `-1/f`).
     Output coupler substrate negative lensing (`f_sub ≈ -R_oc / (n - 1)`) is **not**
     automatically added — include an explicit `thick_lens` or negative thin lens downstream
     when cavity-exit divergence matters.
   - `standing_wave` `output` node in `analyze_system` is evaluated **after** M2 reflection
     (curvature `-R2`, spot radius `w` unchanged); hot-cavity spatial emission correctly uses
     the pre-reflection forward wavefront (`+R2`).
4. **Thermo-cavity & nonlinear boundaries**:
   - Coupled hot-cavity solvers (`coupled_laser_scan`, `scan_saved_thermal_cavity`) model a
     normal-incidence, two-mirror, single axisymmetric side-cooled rod (finite-curvature M2).
   - Full-chain 2D spatial nonlinear snapshots (`beamweft_chain`) evaluate the pulse-peak
     quasi-CW time slice without spatial walk-off, GVD, or crystal self-heating; single-stage
     `nonlinear_field` supports explicit walk-off when called directly.
   - Stimulated Raman solvers (`single_pass_raman` / cascade) require a positive coherent
     Stokes seed; zero seed produces zero Stokes (no spontaneous noise buildup modeled).
   - Check every `LayoutNode`'s own `model_status` in `beamweft_chain` output, not just the
     aggregate chain status.
5. **Artifacts**: Full untruncated arrays and 2D intensity grids are always saved to
   `result.json` / `run.json` / `receiver-*.json` under the returned `artifacts` paths, along
   with an editable `project.beamweft` the user can open directly in the BeamWeft GUI.
