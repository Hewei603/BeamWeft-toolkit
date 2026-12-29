"""Validate the full-capability 0.3.1 standalone toolkit via MCP and independent numerical checks."""

import json
import math
import sys
import tempfile
import unittest
import zipfile
from importlib.util import find_spec
from pathlib import Path
from xml.etree import ElementTree


EXPECTED_TOOLS = {
    "beamweft_capabilities", "beamweft_catalog", "beamweft_schema", "beamweft_materials",
    "beamweft_example", "beamweft_run", "beamweft_scan",
    "beamweft_study", "beamweft_matrix", "beamweft_chain", "beamweft_render", "beamweft_inspect_package",
}


@unittest.skipUnless(find_spec("mcp"), "Install the standalone toolkit requirements to exercise MCP.")
class ToolkitTest(unittest.IsolatedAsyncioTestCase):
    async def test_external_host_full_engine_capabilities(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        command = Path(__file__).with_name("beamweft.py").resolve()
        server = StdioServerParameters(command=sys.executable, args=[str(command), "mcp"])
        with tempfile.TemporaryDirectory(prefix="BeamWeft real user ") as output:
            async with stdio_client(server) as streams, ClientSession(*streams) as host:
                hello = await host.initialize()
                names = {tool.name for tool in (await host.list_tools()).tools}
                self.assertEqual(names, EXPECTED_TOOLS)

                async def call(name, **args):
                    answer = await host.call_tool(name, args)
                    self.assertFalse(answer.isError, answer.content)
                    return json.loads(answer.content[0].text)

                # 1. Capabilities, catalog, schema, materials
                caps = await call("beamweft_capabilities")
                self.assertEqual(caps["version"], (command.parents[1] / "VERSION").read_text().strip())
                self.assertEqual(hello.serverInfo.version, caps["version"])
                self.assertGreaterEqual(caps["study_count"], 50)

                cat = await call("beamweft_catalog", query="shg")
                self.assertTrue(any(item["method"] == "single_pass_shg" for item in cat["studies"]))

                schema = await call("beamweft_schema", target="single_pass_shg")
                self.assertEqual(schema["kind"], "study")
                self.assertIn("fields", schema)
                self.assertIn("minimal_example", schema)
                self.assertNotIn("input_summary_spec", schema)

                full_schema = await call("beamweft_schema", target="single_pass_shg", compact=False)
                self.assertIn("properties", full_schema["schema"])
                self.assertNotIn("input_summary_spec", full_schema)

                # Compact schema cuts huge schemas by >80% and full schema drops duplicate input_summary_spec
                bound_compact = await call("beamweft_schema", target="scan_bound_thermal_cavity")
                bound_full = await call("beamweft_schema", target="scan_bound_thermal_cavity", compact=False)
                self.assertLess(len(json.dumps(bound_compact)), 15000)
                self.assertLess(len(json.dumps(bound_full)), 55000)
                self.assertNotIn("input_summary_spec", bound_full)

                # Simplified stages chain schema + 1-call execution
                chain_schema = await call("beamweft_schema", target="system_chain")
                self.assertIn("stages_fields", chain_schema)
                self.assertIn("stages", chain_schema["minimal_example"])
                uv_run = await call("beamweft_chain", graph=chain_schema["minimal_example"], output=output)
                self.assertEqual(uv_run["status"], "completed")

                # Self-healing validation errors include closest valid field & unit hint & minimal_example
                bad_field = await host.call_tool("beamweft_study", {
                    "method": "coupled_laser_scan",
                    "inputs": {"crystal_length_mm": 10, "output_transmission": 10},
                    "output": output,
                })
                self.assertTrue(bad_field.isError)
                err_text = bad_field.content[0].text
                self.assertIn("gain_length_mm", err_text)
                self.assertIn("0-1 fraction", err_text)
                self.assertIn("Minimal runnable example", err_text)

                # Silent default warnings for active_q and Nd:YAG defaults
                default_run = await call("beamweft_study", method="coupled_laser_scan", output=output, inputs={
                    "pump_powers_w": [20.0],
                })
                self.assertIn("operation", default_run["result"]["defaults_used"])
                joined_warn = " ".join(default_run["result"]["warnings"])
                self.assertIn("active_q", joined_warn)
                self.assertIn("Nd:YAG", joined_warn)

                mat = await call("beamweft_materials", material="yag", wavelength_nm=1064)
                self.assertTrue(mat["in_range"])
                self.assertAlmostEqual(mat["n"], 1.8147, places=3)

                # 2. Example + analytical Gaussian beam check + replay
                template = caps["example_input"]
                demo = await call("beamweft_example", output=output)
                files = {key: Path(path) for key, path in demo["artifacts"].items()}
                ElementTree.parse(files["layout"])
                ElementTree.parse(files["profile"])
                saved_model = json.loads(files["model"].read_text(encoding="utf-8"))
                with zipfile.ZipFile(files["project"]) as package:
                    revision = json.loads(package.read("generated/optical_project-1.json"))
                    self.assertEqual(revision["project"], saved_model)
                    self.assertEqual(revision["analysis"], json.loads(files["result"].read_text(encoding="utf-8")))
                replay = await call("beamweft_run", model=saved_model, output=output)
                self.assertEqual(replay["planes"], demo["planes"])
                self.assertNotEqual(replay["run_id"], demo["run_id"])

                system = template["system"]
                first, lens, last = system["elements"]
                wavelength_mm = system["wavelength_nm"] * 1e-6
                q = complex(first["length_mm"], math.pi * system["input_radius_mm"] ** 2 / wavelength_mm)
                q = 1 / (1 / q - 1 / lens["focal_mm"]) + last["length_mm"]
                expected = math.sqrt(-wavelength_mm / (math.pi * (1 / q).imag))
                self.assertAlmostEqual(demo["planes"]["tangential"]["output"]["radius_mm"], expected)

                # 3. Resonator stability & 1D parameter scan
                cavity = {"title": "Plane-concave resonator", "system": {
                    "mode": "standing_wave", "wavelength_nm": 1064,
                    "elements": [{"kind": "mirror", "name": "M1", "radius_mm": 100},
                                 {"kind": "space", "name": "Gap", "length_mm": 30},
                                 {"kind": "mirror", "name": "M2"}]}}
                stable = await call("beamweft_run", model=cavity, output=output)
                self.assertTrue(stable["stable_both_planes"])
                cavity["system"]["elements"][1]["length_mm"] = 130
                unstable = await call("beamweft_run", model=cavity, output=output)
                self.assertFalse(unstable["stable_both_planes"])
                self.assertNotIn("profile", unstable["artifacts"])

                scan_res = await call("beamweft_scan", mode="1d", output=output, scan={
                    "system": cavity["system"],
                    "element_index": 1, "parameter": "length_mm",
                    "start": 20, "stop": 120, "count": 6,
                })
                self.assertTrue(Path(scan_res["artifacts"]["result"]).is_file())
                ElementTree.parse(Path(scan_res["artifacts"]["plot"]))

                scan2d_res = await call("beamweft_scan", mode="2d", output=output, scan={
                    "system": cavity["system"],
                    "x": {"element_index": 1, "parameter": "length_mm", "start": 20, "stop": 120, "count": 5},
                    "y": {"element_index": 0, "parameter": "radius_mm", "start": 80, "stop": 200, "count": 5},
                })
                ElementTree.parse(Path(scan2d_res["artifacts"]["plot"]))

                # 4. Direct deterministic study calls (phase matching + single-pass SHG + 2D coherent wave field)
                pm = await call("beamweft_study", method="compute_phase_match", output=output, inputs={
                    "crystal": "ktp", "lambda1_nm": 1064.0, "pm_type": "II",
                })
                self.assertEqual(pm["status"], "completed")
                self.assertTrue(Path(pm["artifacts"]["project"]).is_file())
                self.assertGreater(pm["result"]["matched"], 0)

                shg = await call("beamweft_study", method="single_pass_shg", output=output, inputs={
                    "material": "KTP", "parameter_basis": "test", "polarization_basis": "test",
                    "length_mm": 5.0, "effective_area_mm2": 0.5, "temperature_c": 25.0,
                    "valid_temperature_c": [20.0, 30.0], "valid_wavelength_nm": [500.0, 1100.0],
                    "d_eff_pm_per_v": 3.0, "fundamental_nm": 1064.0,
                    "n_fundamental": 1.75, "n_harmonic": 1.75, "fundamental_w": 100.0,
                })
                self.assertEqual(shg["status"], "completed")
                self.assertGreater(shg["result"]["converted_power_w"], 0.0)
                self.assertIn("chart", shg["artifacts"])
                ElementTree.parse(Path(shg["artifacts"]["chart"]))

                # 5. Full SystemChain execution & editable .beamweft + chain_layout.svg export
                chain = await call("beamweft_chain", output=output, graph={
                    "title": "Simple single-pass chain test",
                    "nodes": [
                        {
                            "uid": "sec1", "kind": "layout", "label": "Single pass bench",
                            "project": example_model_for_chain(),
                        },
                        {
                            "uid": "pm1", "kind": "study", "label": "KTP SHG PM",
                            "method": "compute_phase_match", "section": "sec1",
                            "inputs": {"crystal": "ktp", "lambda1_nm": 1064.0, "pm_type": "II"},
                        },
                    ],
                    "edges": [],
                    "physical_links": [],
                })
                self.assertEqual(chain["status"], "completed")
                self.assertTrue(Path(chain["artifacts"]["project"]).is_file())
                ElementTree.parse(Path(chain["artifacts"]["chain_layout"]))

                # 6. Dedicated beamweft_render re-rendering in dark theme
                run_dir = str(Path(stable["artifacts"]["result"]).parent)
                rendered = await call("beamweft_render", source=run_dir, kind="auto", theme="dark", title="Dark Cavity")
                ElementTree.parse(Path(rendered["artifacts"]["layout"]))
                ElementTree.parse(Path(rendered["artifacts"]["profile"]))
                if "overview" in rendered["artifacts"]:
                    self.assertTrue(Path(rendered["artifacts"]["overview"]).read_bytes().startswith(b"\x89PNG"))

                # 6. Error handling keeps server alive
                invalid = await host.call_tool("beamweft_run", {"model": {"unknown": 1}, "output": output})
                self.assertTrue(invalid.isError)
                self.assertTrue(invalid.content)
                await call("beamweft_capabilities")


def example_model_for_chain():
    return {
        "title": "Bench",
        "system": {
            "mode": "single_pass", "wavelength_nm": 1064, "input_radius_mm": 0.3,
            "elements": [{"uid": "g1", "name": "Air", "kind": "space", "length_mm": 50}],
        },
    }


class Wave1ContractTest(unittest.TestCase):
    def test_package_opens_selected_study_with_original_material_sources(self):
        import beamweft as bw

        engine, case_id = bw._case_session(None, "Thermal history", "custom")
        self.addCleanup(engine.dispose)
        study, provider = bw.study_registry()["coupled_laser_scan"]
        args = dict(operation="cw", pump_powers_w=[12.], medium_preset="Yb:YAG")
        first = bw.run_study(engine, case_id, study, provider, args)
        bw.run_study(engine, case_id, study, provider, {**args, "medium_preset": "Nd:YAG"})
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "history.beamweft"
            with bw.Session(engine) as db:
                bw.write_package(db, db.get(bw.ExperimentCase, case_id), bundle, bw.Principal("test", "user"),
                                 opening_study_id=first["study_record"]["id"])
            replay = bw.calculate(bundle, directory)["result"]
            self.assertEqual(replay["medium_preset"], "Yb:YAG")
            self.assertEqual(replay["resolved_material"], first["resolved_material"])
            self.assertEqual(replay["medium_preset_applied"]["fields_overridden"], [])

    def test_crystal_temperature_guard_survives_matrix_and_reopening(self):
        import beamweft as bw

        with tempfile.TemporaryDirectory() as directory:
            method = "crystal_directional_conversion"
            setup = {"material":"ktp", "first_nm":1064}
            trial = bw.execute_study(method, {**setup, "temperature_c":315}, directory)
            replay = bw.calculate(trial["artifacts"]["project"], directory)
            for run in (trial, replay):
                self.assertEqual(run["status"], "partial")
                self.assertTrue(run["result"]["warnings"])
                self.assertIsNone(run["result"]["temperature_evidence"]["calibration_range_c"])
            mx = bw.run_matrix(method=method, base_inputs=setup,
                               axes=[{"field":"temperature_c", "values":[25, 315]}],
                               metrics=["converted_power_w"], output=directory)
            self.assertEqual(mx["status"], "partial")
            self.assertEqual(mx["completed_points"], 1)
            self.assertIn("extrapolation", mx["title"])
            data = json.loads(Path(mx["artifacts"]["matrix_json"]).read_text(encoding="utf-8"))
            self.assertFalse(data["rows"][0]["temperature_evidence"]["warnings"])
            self.assertEqual(data["rows"][1]["temperature_evidence"]["evaluated_c"], 315)
            self.assertEqual(data["rows"][1]["warnings"], trial["result"]["warnings"])

    def test_matrix_preserves_material_and_does_not_pass_missing_readings(self):
        import beamweft as bw

        with tempfile.TemporaryDirectory() as directory:
            mx = bw.run_matrix(method="coupled_laser_scan",
                               base_inputs={"medium_preset": "Nd:YLF", "operation": "cw"},
                               axes=[{"field": "pump_powers_w", "values": [[0.], [15.]]}],
                               metrics=["rows.0.output_m2"], output=directory)
            archive = json.loads(Path(mx["artifacts"]["matrix_json"]).read_text(encoding="utf-8"))
            self.assertEqual(mx["status"], "partial")
            self.assertEqual(archive["base_inputs"]["medium_preset"], "Nd:YLF")
            self.assertEqual(archive["rows"][0]["status"], "partial")
            self.assertIn("rows.0.output_m2", str(mx["warnings"]))
            self.assertIn("constants_used", archive["rows"][1]["resolved_material"])


    def test_all_registered_studies_have_valid_and_runnable_minimal_examples(self):
        runtime_dir = str(Path(__file__).resolve().parent)
        if runtime_dir not in sys.path:
            sys.path.insert(0, runtime_dir)
        import beamweft
        import schema_helpers as sh

        reg = beamweft.study_registry()
        self.assertGreaterEqual(len(reg), 64)
        for name, (study, _provider) in sorted(reg.items()):
            with self.subTest(study=name):
                ex = sh.minimal_example_for(name, study.inputs)
                self.assertIsNotNone(ex, f"Missing minimal_example for {name}")
                parsed = study.inputs.model_validate(ex)
                if not study.uses_original_files:
                    out = study.compute(parsed)
                    if isinstance(out, dict):
                        self.assertNotIn(out.get("status"), ("error", "failed"), f"{name}: {out}")

    def test_self_healing_validation_suggests_close_fields_for_common_typos(self):
        runtime_dir = str(Path(__file__).resolve().parent)
        if runtime_dir not in sys.path:
            sys.path.insert(0, runtime_dir)
        import beamweft

        cases = [
            ("coupled_laser_scan", {"crystal_length_mm": 10}, "gain_length_mm"),
            ("coupled_laser_scan", {"output_coupler_T": 0.1}, "output_transmission"),
            ("coupled_laser_scan", {"pump_power_w": 20}, "pump_powers_w"),
            ("coupled_laser_scan", {"output_transmission": 10}, "0-1 fraction"),
            ("coupled_laser_scan", {"roundtrip_passive_loss": 2}, "0-1 fraction"),
            ("cw_saturated_output", {"output_transmission": 0.1}, "output_coupler_transmission"),
            ("cw_saturated_output", {"output_coupler_transmission": 15}, "0-1 fraction"),
            ("compute_phase_match", {"wavelength_nm": 1064, "crystal": "bbo"}, "lambda1_nm"),
            ("fit_power_curve", {"pump_powers_w": [1, 2, 3], "output_w": [0, 1, 2], "pump_basis": "incident"}, "pump_w"),
            ("analyze_cavity_misalignment", {"system": {"mode": "standing_wave", "wavelength_nm": 1064, "elements": []}, "perturbations": []}, "errors"),
        ]
        for method, bad_inputs, expected_hint in cases:
            with self.subTest(method=method, expected_hint=expected_hint):
                with self.assertRaises(ValueError) as ctx:
                    beamweft.execute_study(method, bad_inputs)
                self.assertIn(expected_hint, str(ctx.exception))
                self.assertIn("Minimal runnable example", str(ctx.exception))

    def test_unit_magnitude_warning_is_non_blocking(self):
        runtime_dir = str(Path(__file__).resolve().parent)
        if runtime_dir not in sys.path:
            sys.path.insert(0, runtime_dir)
        import schema_helpers as sh

        warns = sh.check_unit_warnings({"pump_radius_mm": 300.0, "rod_radius_mm": 1.5})
        self.assertTrue(any("pump_radius_mm" in w and "mm" in w for w in warns))
        self.assertEqual(sh.check_unit_warnings({"pump_radius_mm": 0.3, "rod_radius_mm": 1.5}), [])

    def test_wave2_and_wave3_zero_glue_contracts(self):
        runtime_dir = str(Path(__file__).resolve().parent)
        if runtime_dir not in sys.path:
            sys.path.insert(0, runtime_dir)
        import beamweft

        with tempfile.TemporaryDirectory(prefix="beamweft-w23-") as td:
            # 2.1 + 2.2: Hot-cavity probes + Nd:YVO4 preset
            r1 = beamweft.execute_study("coupled_laser_scan", {
                "operation": "cw", "medium_preset": "Nd:YVO4 (a-cut, 1 at%, π)",
                "pump_powers_w": [20.0], "cavity_length_mm": 300.0, "crystal_start_mm": 5.0,
                "gain_length_mm": 10.0, "rod_radius_mm": 1.5, "output_radius_mm": 500.0,
                "output_transmission": 0.01, "roundtrip_passive_loss": 0.01,
                "absorption_fraction": 0.95, "pump_yield": 0.95, "pump_radius_mm": 0.3,
                "probe_positions_mm": [150.0],
            }, td)
            probe = r1["result"]["rows"][0]["probes"][0]
            self.assertAlmostEqual(probe["w_t_um"], 438.2856, places=2)
            self.assertAlmostEqual(probe["circulating_power_two_way_w"], 2 * probe["circulating_power_one_way_w"], places=6)
            self.assertAlmostEqual(probe["d90_um"], math.sqrt(2 * math.log(10)) * probe["w_t_um"], places=6)
            self.assertIn("medium_preset_applied", r1["result"])

            # 2.3: Fiber pump imaging
            r3 = beamweft.execute_study("fiber_pump_imaging", {
                "pump_wavelength_nm": 808.0, "core_diameter_um": 400.0, "fiber_na": 0.22,
                "source_z_mm": 0.0, "collimator_z_mm": 30.0, "collimator_f_mm": 30.0,
                "focus_lens_z_mm": 100.0, "focus_f_mm": 50.0,
                "crystal_front_mm": 148.0, "crystal_length_mm": 10.0, "pump_index": 2.18,
            }, td)
            self.assertAlmostEqual(r3["result"]["w_min_um"], 333.3163, places=2)
            self.assertAlmostEqual(r3["result"]["m2"], 171.0768, places=2)

            # 2.4: Named CSV ingestion ignoring index col & converting mW -> W
            csv_p = Path(td) / "power.csv"
            csv_p.write_text("index,pump_W,output_mW\n0,1,0\n1,2,100\n2,5,1600\n3,10,4100\n4,15,6600\n", encoding="utf-8")
            r5 = beamweft.execute_study("fit_power_curve", {"data_file": str(csv_p), "pump_basis": "incident"}, td)
            self.assertAlmostEqual(r5["result"]["slope_efficiency_pct"], 50.0, delta=0.5)
            self.assertEqual(r5["result"]["csv_ingestion"]["ignored_index_columns"], ["index"])

            # 3.1: Generic 2D matrix sweep
            mat = beamweft.run_matrix(
                method="cw_saturated_output",
                base_inputs={"medium_preset": "Nd:YVO4", "pump_power_w": 20.0},
                axes=[
                    {"field": "output_coupler_transmission", "values": [0.05, 0.10]},
                    {"field": "roundtrip_passive_loss", "values": [0.01, 0.02]},
                ],
                metrics=["output_power_w"],
                output=td,
            )
            self.assertEqual(len(mat["matrices"]["output_power_w"]), 2)
            self.assertEqual(len(mat["matrices"]["output_power_w"][0]), 2)
            self.assertTrue(Path(mat["artifacts"]["summary_md"]).is_file())

            # 3.2: Simulation vs CSV overlay
            sim = beamweft.execute_study("cw_saturated_output", {"medium_preset": "Nd:YVO4", "pump_power_w": 20.0}, td)
            meas_p = Path(td) / "meas.csv"
            meas_p.write_text("index,pump_W,output_W\n0,5,1.0\n1,10,3.5\n2,15,6.0\n3,20,8.5\n", encoding="utf-8")
            ov = beamweft.render_artifacts(Path(sim["artifacts"]["result"]).parent, kind="overlay", measured_csv=str(meas_p))
            self.assertIn("rmse", ov["comparison"])
            self.assertTrue(Path(ov["artifacts"]["overlay_svg"]).is_file())

            # 3.3: Thermal-state cavity misalignment with probes
            mis = beamweft.execute_study("analyze_cavity_misalignment", {
                "from_thermal_run": str(Path(r1["artifacts"]["result"]).parent),
                "errors": [{"uid": "oc", "tilt_t_mrad": 0.1}],
                "probe_positions_mm": [0.0, 150.0],
            }, td)
            self.assertAlmostEqual(mis["result"]["probes"][0]["abs_offset_t_um"], 28.8311, places=2)
            self.assertAlmostEqual(mis["result"]["probes"][1]["abs_offset_t_um"], 15.1649, places=2)

    def test_field_test_seven_polish_contracts(self):
        runtime_dir = str(Path(__file__).resolve().parent)
        if runtime_dir not in sys.path:
            sys.path.insert(0, runtime_dir)
        import beamweft

        with tempfile.TemporaryDirectory(prefix="beamweft-polish7-") as td:
            sp2_out = Path(td) / "sp2_study"
            sp2_inputs = {
                "operation": "cw",
                "medium_preset": "Nd:YVO4",
                "pump_powers_w": [5.0, 10.0, 15.0, 20.0],
                "cavity_length_mm": 310.0,
                "crystal_start_mm": 2.0,
                "gain_length_mm": 8.0,
                "rod_radius_mm": 1.5,
                "pump_radius_mm": 0.35,
                "output_radius_mm": 2000.0,
                "output_transmission": 0.005,
                "roundtrip_passive_loss": 0.015,
                "absorption_fraction": 0.95,
                "pump_yield": 0.95,
                "probe_positions_mm": [155.0],
                "intracavity_apertures": [{"z_mm": 12.0, "diameter_mm": 2.4, "name": "ModeIris"}],
            }
            st = beamweft.execute_study("coupled_laser_scan", sp2_inputs, output=sp2_out)
            res_path = Path(st["artifacts"]["result"])
            raw = json.loads(res_path.read_text(encoding="utf-8"))

            # 1. Unambiguous d90_encircled_um & d_90pct_peak_um
            probe = raw["rows"][-1]["probes"][0]
            self.assertAlmostEqual(probe["d90_encircled_um"], math.sqrt(2 * math.log(10)) * probe["w_t_um"], places=6)
            self.assertAlmostEqual(probe["d_90pct_peak_um"], math.sqrt(-2 * math.log(0.90)) * probe["w_t_um"], places=6)
            self.assertAlmostEqual(probe["d90_um"], probe["d90_encircled_um"], places=6)

            # 2. medium_preset & resolved_material written back into result.json
            self.assertEqual(raw["medium_preset"], "Nd:YVO4 (a-cut, 1 at%, π)")
            self.assertIn("constants_used", raw["resolved_material"])
            self.assertAlmostEqual(raw["resolved_material"]["constants_used"]["conductivity_w_mk"], 5.23, places=3)

            # 3 & 6b. beamweft_render auto-descends into single study-* subfolder AND renders hot-cavity layout
            rn_layout = beamweft.render_artifacts(sp2_out, kind="layout", theme="light")
            self.assertIn("layout", rn_layout["artifacts"])
            ElementTree.parse(Path(rn_layout["artifacts"]["layout"]))
            self.assertIn("layout", st["artifacts"])

            # 4. overlay works on direct result.json path with manual sim_x='pump_w', sim_y='output_w'
            csv_p = Path(td) / "sp2_meas.csv"
            csv_p.write_text("pump_w,output_w\n5,1.0\n10,2.5\n15,4.0\n20,5.5\n", encoding="utf-8")
            rn_ov = beamweft.render_artifacts(
                res_path, kind="overlay", measured_csv=csv_p, sim_x="pump_w", sim_y="output_w", theme="light",
            )
            self.assertEqual(rn_ov["comparison"]["n_points"], 4)
            self.assertTrue(Path(rn_ov["artifacts"]["overlay_png"]).is_file())

            # 5. beamweft_matrix friendly labels + multi-metric combined & per-metric charts
            mx = beamweft.run_matrix(
                method="coupled_laser_scan",
                base_inputs={**sp2_inputs, "pump_powers_w": [15.0]},
                axes=[{"field": "output_transmission", "values": [0.005, 0.01, 0.02]}],
                metrics=["rows.0.probes.0.peak_irradiance_two_way_kw_cm2", "rows.0.output_m2"],
                output=Path(td) / "mx",
            )
            self.assertEqual(
                mx["metric_labels"]["rows.0.probes.0.peak_irradiance_two_way_kw_cm2"],
                "Spatial Peak Irradiance (total, time-averaged, kW/cm²)",
            )
            self.assertEqual(mx["metric_labels"]["rows.0.output_m2"], "Beam Quality M²")
            self.assertIn("chart_0_png", mx["artifacts"])
            self.assertIn("chart_1_png", mx["artifacts"])
            self.assertTrue(Path(mx["artifacts"]["chart_png"]).read_bytes().startswith(b"\x89PNG"))

            # 6a. intensity.png is properly masked and annotated (not a blank yellow disk)
            intensity_png = Path(st["artifacts"]["intensity_png"])
            self.assertTrue(intensity_png.read_bytes().startswith(b"\x89PNG"))
            from PIL import Image
            import numpy as np
            arr = np.asarray(Image.open(intensity_png))
            self.assertGreater(len(np.unique(arr.reshape(-1, 3), axis=0)), 200)

            # 7. Hard-aperture Fox-Li mode selection present & physically monotonic
            ap = raw["rows"][-1]["aperture_mode_selection"]
            self.assertTrue(ap["converged"])
            self.assertGreater(ap["tem01_star_roundtrip_diffraction_loss"], ap["tem00_roundtrip_diffraction_loss"])
            self.assertGreater(ap["mode_discrimination_ratio"], 2.0)


if __name__ == "__main__":
    unittest.main()
