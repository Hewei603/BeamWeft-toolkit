# BeamWeft Physics Boundaries & Study Map

Reference notes verified against reZonator 2 (double-precision agreement `0` to `8e-16` across
linear, folded oblique, thick-lens, GRIN, and ring cavities), 2D FFT ISO 11146 thermal M²
checks, and analytical SHG/Raman/Fresnel solutions.

## Study Categories (51 Built-in Deterministic Studies)

Always call `beamweft_schema("<method>")` (or `schema <method>`) before constructing inputs
for an unfamiliar method; all input models use `extra="forbid"` and strict physical bounds.

- **`resonators_optics`**: `analyze_optical_system`, `analyze_observation_planes`,
  `hermite_gaussian_cavity_mode`, `propagate_paraxial_sections`, `gaussian_fiber_injection`,
  `solve_port_network`, `spatial_port_field`, `compare_section_modes`,
  `compare_transverse_centers`, plus device laws (`aligned_lens_power`, `faraday_isolator`,
  `principal_axis_transmission`, `active_q_gate_transmission`).
- **`thermo_and_laser_dynamics`**: `radial_heat_balance`, `side_cooled_crystal_response`,
  `coupled_laser_scan`, `scan_saved_thermal_cavity`, `scan_bound_thermal_cavity`,
  `search_coupled_laser_targets`, `four_level_modal_gain`, `measured_modal_gain`,
  `absorbed_mode_area`, `cw_roundtrip_balance`, `cw_saturated_output`, `active_q_switch`,
  `frantz_nodvik_amplifier`.
- **`nonlinear_and_raman`**: `compute_phase_match`, `lookup_nonlinear_crystal`,
  `crystal_directional_conversion`, `resolved_crystal_pulse`, `single_pass_shg`,
  `single_pass_sfg`, `single_pass_raman`, `prepare_crystal_drive`,
  `nonlinear_waveform_cascade`, `waveform_receiver_readout`.
- **`wave_ray_and_coatings`**: `propagate_coherent_field`, `sample_coherent_intensity_map`,
  `lens_focal_intensity`, `assemble_ray_bundle`, `propagate_ray_bundle`,
  `sample_phase_space_source`, `compute_coating`, `compare_pulse_surface_load`.
- **`measurement_and_fitting`**: `fit_beam_caustic`, `predict_caustic_widths`,
  `fit_power_curve`, `measure_image_moments`, `compare_intensity_maps`,
  `fit_transverse_registration`.
- **`full_chain_adapters`**: `pump_budget_operating_points`.

## Detailed Caveats & Conventions

1. **Odd-mirror planar ring cavities (3-mirror, 5-mirror)**:
   - Like reZonator 2, mirrors do not inject a tangential `-I` parity matrix. Fundamental
     stability (`|m| < 1`), spot radius `w`, and wavefront curvature `R` are strictly
     invariant under `M -> -M`; only the sign of tangential `m` flips (relevant if analyzing
     odd-order Hermite–Gaussian Gouy phase or misalignment sensitivity).
2. **Legacy `cavity_design` / `design.py` thermal-lens tolerance unit**:
   - Note that standalone `design.thermal_lens_margin` reports in-medium dioptres
     (`D_air / n`) when an intracavity crystal with `n > 1` is present, whereas
     `coupled_laser_scan` / `thermo_resonator` internally multiplies back by `n` and works in
     standard air-equivalent dioptres `D_air = 1000 / f_air_mm`. Always quote thermal lens
     focal lengths with explicit air-equivalent vs in-medium basis.
3. **2D Spatial Grid & Aperture Checks**:
   - Default chain spatial snapshots use a `3.2 mm` transverse window (`256×256`, checked
     against `192×192`). For beams with diameter approaching >1.5 mm or rapid divergence,
     inspect `edge_fraction` and grid warnings in the solver receipt, or invoke
     `propagate_coherent_field` directly with a custom window/sampling.
4. **Local File Studies (`measure_image_moments`, `lens_focal_intensity`)**:
   - Pass `local_files={"image": "/abs/path/to/file.png"}` (or CLI `--file image=/path/to/file.png`)
     so the toolkit hashes and binds the file into the ephemeral case automatically.
5. **Material Dispersion**:
   - Call `beamweft_materials("<name>", wavelength_nm)` before relying on refractive indices.
     Always check `in_range`; do not extrapolate past Sellmeier validity ranges without stating
     the caveat.
6. **Pulse Amplifier & Q-Switch Validity Guards**:
   - `frantz_nodvik_amplifier` enforces short-pulse bounds (`τ_p <= 1%` of upper-state lifetime
     and `>= 10×` lower-state relaxation time).
   - `active_q_switch` checks periodic fixed-point convergence across consecutive periods,
     step/tolerance refinement, energy balance (`< 1e-6`), and hold-off pre-lasing (`gh`).
     If a row reports `converged: false` or `publishable: false`, report that honestly rather
     than quoting it as a valid operating point.
