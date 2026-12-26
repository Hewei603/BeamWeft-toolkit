# BeamWeft Physics Boundaries & Study Map

Reference notes verified against reZonator 2 (double-precision agreement `0` to `8e-16` across
linear, folded oblique, thick-lens, GRIN, and ring cavities), 2D FFT ISO 11146 thermal M²
checks, and analytical SHG/Raman/Fresnel solutions.

## Study Categories

Always call `beamweft_schema("<method>")` (or `schema <method>`) before constructing inputs
for an unfamiliar method; all input models use `extra="forbid"` and strict physical bounds.

- **`resonators_optics`**: `analyze_optical_system`, `analyze_observation_planes`, `analyze_cavity_misalignment`,
  `hermite_gaussian_cavity_mode`, `propagate_paraxial_sections`, `gaussian_fiber_injection`,
  `solve_port_network`, `spatial_port_field`, `compare_section_modes`,
  `compare_transverse_centers`, `fiber_pump_imaging`, plus device laws (`aligned_lens_power`, `faraday_isolator`,
  `principal_axis_transmission`, `active_q_gate_transmission`).
- **`thermo_and_laser_dynamics`**: `radial_heat_balance`, `side_cooled_crystal_response`,
  `coupled_laser_scan`, `scan_saved_thermal_cavity`, `scan_bound_thermal_cavity`,
  `search_coupled_laser_targets`, `four_level_modal_gain`, `measured_modal_gain`,
  `absorbed_mode_area`, `cw_roundtrip_balance`, `cw_saturated_output`, `active_q_switch`,
  `frantz_nodvik_amplifier`, `passive_q_switch`, `lookup_laser_medium`.
- **`nonlinear_and_raman`**: `compute_phase_match`, `lookup_nonlinear_crystal`,
  `crystal_directional_conversion`, `resolved_crystal_pulse`, `single_pass_shg`,
  `single_pass_sfg`, `single_pass_dfg_opa`, `nanosecond_opo_model`, `intracavity_shg_cw`, `single_pass_raman`, `prepare_crystal_drive`,
  `nonlinear_waveform_cascade`, `waveform_receiver_readout`.
- **`wave_ray_and_coatings`**: `propagate_coherent_field`, `sample_coherent_intensity_map`,
  `lens_focal_intensity`, `assemble_ray_bundle`, `propagate_ray_bundle`,
  `sample_phase_space_source`, `compute_coating`, `ultrafast_dispersion_compressor`, `ultrafast_pulse_propagation`, `compare_pulse_surface_load`.
- **`measurement_and_fitting`**: `fit_beam_caustic`, `predict_caustic_widths`,
  `fit_power_curve`, `measure_image_moments`, `compare_intensity_maps`,
  `fit_transverse_registration`, `findlay_clay_analysis`, `caird_analysis`.
- **`full_chain_adapters`**: `pump_budget_operating_points`.

## Detailed Caveats & Conventions

1. **Odd-mirror planar ring cavities (3-mirror, 5-mirror)**:
   - Like reZonator 2, mirrors do not inject a tangential `-I` parity matrix. Fundamental
     stability (`|m| < 1`), spot radius `w`, and wavefront curvature `R` are strictly
     invariant under `M -> -M`; only the sign of tangential `m` flips (relevant if analyzing
     odd-order Hermite–Gaussian Gouy phase or misalignment sensitivity).
2. **Thermal lens units**
   - Design margins and coupled thermal solvers use air-equivalent power in dioptres with
     `D_air = 1000 / thermal_focal_mm`. Inside the crystal, `internal_focal_mm = n * thermal_focal_mm`.
     For existing design analysis requests, `thermal_f_mm` retains its internal-medium units.
3. **Spatial sampling**
   - Use the actual transverse window and grid convergence returned by the chain.
     Axial profiles use each sample’s `system_z_mm` for distance along the physical route.
4. **Local File Studies (`measure_image_moments`, `lens_focal_intensity`)**:
   - Pass `local_files={"image": "/abs/path/to/file.png"}` (or CLI `--file image=/path/to/file.png`)
     so the toolkit hashes and binds the file into the ephemeral case automatically.
5. **Material Dispersion**:
   - Call `beamweft_materials("<name>", wavelength_nm)` before relying on refractive indices.
     Always check `in_range`; do not extrapolate past Sellmeier validity ranges without stating
     the caveat.
   - For nonlinear crystals, check temperature_evidence and warnings. The −50 to 300 °C
     interval is a general screening rule. An unknown material calibration range remains
     unset. Treat out-of-range values as exploratory only and recompute the orientation
     after changing temperature. Never promote a partial result to a verified output.
6. **Pulse Amplifier & Q-Switch Validity Guards**:
   - `frantz_nodvik_amplifier` enforces short-pulse bounds (`τ_p <= 1%` of upper-state lifetime
     and `>= 10×` lower-state relaxation time).
   - `active_q_switch` checks periodic fixed-point convergence across consecutive periods,
     step/tolerance refinement, energy balance (`< 1e-6`), and hold-off pre-lasing (`gh`).
7. **Intracavity hard apertures (`intracavity_apertures` & `clear_aperture`)**:
   - `coupled_laser_scan` and `scan_saved_thermal_cavity` accept `intracavity_apertures: [{z_mm, diameter_mm, name}]`
     to estimate Fox–Li round-trip diffraction losses for `TEM00` ($\ell=0$), `TEM01*` ($\ell=1$, degenerate
     with `HG10`/`HG01` in circular symmetry), and `TEM10` ($\ell=0$, 2nd radial mode) in an orthonormal
     generalized Laguerre–Gaussian basis with exact segment-by-segment Gouy phases (`row["aperture_mode_selection"]`).
   - By default (`apply_aperture_loss_to_power: false`), `aperture_mode_selection` is diagnostic and leaves
     the rate-equation passive loss unchanged; set `apply_aperture_loss_to_power: true` to fold
     `tem00_roundtrip_diffraction_loss` directly into the thermal-optical power balance (`1 - L_eff = (1 - L_pass)*(1 - L_ap)`).
   - Saved entrance apertures and axial stops share the same masks for diffraction loss, hot-mode M²
     and optional power feedback. Coincident openings use the smallest diameter. The radial model uses
     a centred inscribed circle for noncircular openings and rejects decentered stops. Check convergence
     before using the loss or M². An unconverged loss blocks power feedback.
8. **Hot-cavity probes (`probe_positions_mm`) & thermal misalignment**:
   - `coupled_laser_scan` and `scan_saved_thermal_cavity` support `probe_positions_mm` to report
     Gaussian `w_t/w_s`, one-way circulating power (`P_out / T_oc`), two-way standing-wave
     incoherent power (`2 * P_oneway`), spatial peak irradiance (`2 * P / (pi * w_t * w_s)`), and beam widths.
     In a ring the total equals the one-way value. Q-switched powers and irradiances use cycle
     averages (see `power_time_basis`). Pulse damage analysis requires separate intra-pulse data. Widths include
     `d90_encircled_um` (`= d90_um = sqrt(2 ln 10) * w`, 90% encircled energy diameter),
     `d_90pct_peak_um` (`= sqrt(-2 ln 0.90) * w`, full width at 90% peak irradiance, SP2 convention),
     `d_fwhm_um` (`= sqrt(2 ln 2) * w`), and `d_1e2_um` (`= 2 * w`).
   - `analyze_cavity_misalignment` accepts `thermal_cavity` (or `from_thermal_run` / `thermal_focal_mm`)
     and `probe_positions_mm` to compute exact closed-orbit optical-axis shifts in the converged hot state.
