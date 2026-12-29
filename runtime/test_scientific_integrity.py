"""Adversarial regression checks for reproducible scientific toolkit outputs."""
from dataclasses import replace
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import beamweft as bw
import batch_tools as batch


class ScientificIntegrity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, name, payload):
        path = self.root / name
        path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
        return path

    def sweep(self, **params):
        params.setdefault("metrics", ["output_power_w"])
        params.setdefault("axes", {"pump_power_w": [5., 10.]})
        return bw.run_matrix(method="cw_saturated_output", base_inputs={"medium_preset": "Nd:YAG"},
                             output=self.root, **params)

    def test_matrix_axes_cannot_overwrite_one_another(self):
        for second in ("pump_power_w", ".pump_power_w", "pump_power_w.units"):
            with self.subTest(second=second), self.assertRaises(ValueError):
                self.sweep(axes=[{"field": "pump_power_w", "values": [1., 2.]},
                                 {"field": second, "values": [10., 20.]}])

    def test_duplicate_metrics_cannot_shift_results_by_one_column(self):
        with self.assertRaises(ValueError):
            self.sweep(metrics=["output_power_w", "output_power_w"])

    def test_matrix_typo_cannot_fall_back_to_defaults(self):
        spec = {"method": "cw_saturated_output", "base_input": {"medium_preset": "Nd:YLF"},
                "axes": {"pump_power_w": [10., 20.]}, "metrics": ["output_power_w"]}
        with self.assertRaises(ValueError):
            bw.run_matrix(spec, output=self.root)

    def test_no_result_can_be_published_for_an_interrupted_matrix_export(self):
        with patch.object(bw, "save_json", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.sweep()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_interrupted_study_preserves_prior_results(self):
        retained = self.write("existing.json", {"status": "completed"})
        with patch.object(bw, "save_json", side_effect=OSError("disk full")), self.assertRaises(OSError):
            bw.execute_study("cw_saturated_output", {"pump_power_w": 5}, self.root)
        self.assertEqual(list(self.root.iterdir()), [retained])
        self.assertEqual(json.loads(retained.read_text()), {"status": "completed"})

    def test_invalid_rows_are_not_interpolated_by_the_fallback_renderer(self):
        series = [{"x": [1, 2, 3, 4], "y": [2, 4, None, 8]}]
        svg = batch._fallback_svg_lines(series, None, "t", "u", "Gapped", [], "light")
        paths = ET.fromstring(svg).findall("{*}path")
        self.assertEqual(sum(path.attrib["d"].count("L") for path in paths), 1)

    def test_invalid_rows_are_not_interpolated_by_matplotlib(self):
        series = [{"x": [1, 2, 3, 4], "y": [2, 4, None, 8]}]
        panels = [{"y_label": str(i), "series": series} for i in range(2)]
        for count in (1, 2):
            with self.subTest(panels=count):
                rendered = batch._render_matplotlib_multi_panel(panels=panels[:count])
                if rendered is None:
                    self.skipTest("matplotlib absent")
                paths = [el.attrib["d"] for el in ET.fromstring(rendered[0]).findall(".//{*}path")
                         if "stroke: #1d4ed8" in el.get("style", "") and "fill: none" in el.get("style", "")]
                self.assertEqual(len(paths), count)
                self.assertTrue(all(path.count("M") == 2 and path.count("L") == 1 for path in paths), paths)

    def test_measured_diameter_on_independent_axis_matches_simulation(self):
        source = self.write("result.json", {"rows": [{"diameter_um": x, "power_w": x / 100}
                                                    for x in (200, 400, 800)]})
        table = self.write("table.csv", "diameter_mm,power_mW\n0.2,2000\n0.4,4000\n")
        overlay = bw.render_artifacts(source, kind="overlay", measured_csv=table,
                                      sim_x="diameter_um", sim_y="power_w",
                                      x_column="diameter_mm", y_column="power_mW")
        self.assertAlmostEqual(overlay["comparison"]["rmse"], 0)
        self.assertAlmostEqual(overlay["comparison"]["points"][0]["x"], .1)
        self.assertAlmostEqual(overlay["csv_ingestion"]["x_scale_to_canonical"], .5)

    def test_no_hot_solution_for_an_unconverged_thermal_row(self):
        self.write("inputs.json", {"operation": "cw", "pump_powers_w": [20.]})
        self.write("result.json", {"rows": [{"pump_w": 20., "status": "outside_model", "converged": False}]})
        with self.assertRaises(ValueError):
            bw.execute_study("analyze_cavity_misalignment",
                             {"from_thermal_run": str(self.root), "errors": [{"uid": "oc", "tilt_t_mrad": .1}]},
                             self.root)

    def test_unconverged_last_iterate_is_not_a_valid_hot_solution(self):
        self.write("inputs.json", {"operation": "cw", "pump_powers_w": [15.]})
        self.write("result.json", {"rows": [{"pump_w": 15., "status": "thermal_not_converged",
                                               "converged": False, "thermal_focal_mm": 420.}]})
        with self.assertRaisesRegex(ValueError, "did not converge"):
            bw.execute_study("analyze_cavity_misalignment",
                             {"from_thermal_run": str(self.root), "errors": [{"uid": "oc", "tilt_t_mrad": .1}]},
                             self.root)

    def test_empty_arrays_are_not_an_invitation_to_assume_default_physics(self):
        with self.assertRaises(ValueError):
            bw.execute_study("cw_saturated_output", [], self.root)

    def test_same_number_of_columns_as_observations(self):
        mx = self.sweep(axes={"pump_power_w": [5., 10.]})
        self.assertEqual(len(mx["matrices"]["output_power_w"]), 2)
        self.assertGreater(mx["matrices"]["output_power_w"][1], mx["matrices"]["output_power_w"][0])
        saved = json.loads(Path(mx["artifacts"]["matrix_json"]).read_text(encoding="utf-8"))
        for index, row in enumerate(saved["rows"]):
            self.assertEqual(row["coords"]["pump_power_w"], mx["axes"][0]["values"][index])
            self.assertEqual(row["metrics"]["output_power_w"], mx["matrices"]["output_power_w"][index])

    def test_missing_thermal_inputs_cannot_silently_select_default_geometry(self):
        self.write("result.json", {"rows": [{"pump_w": 20., "status": "ok", "thermal_focal_mm": 500.}]})
        with self.assertRaises(ValueError):
            bw.execute_study("analyze_cavity_misalignment",
                             {"from_thermal_run": str(self.root), "errors": [{"uid": "oc", "tilt_t_mrad": .1}]},
                             self.root)

    def test_saved_thermal_row_requires_consistent_inputs(self):
        data = {"operation": "cw", "medium_preset": "Nd:YAG", "pump_powers_w": [0., 9.]}
        run = bw.execute_study("coupled_laser_scan", data, self.root)
        params = {"from_thermal_run": run["artifacts"]["result"], "thermal_pump_index": 1,
                  "errors": [{"uid": "oc", "tilt_t_urad": 40.}], "probe_positions_mm": [0.]}
        good = bw.execute_study("analyze_cavity_misalignment", params, self.root)
        self.assertEqual(good["status"], "completed")
        direct = bw.execute_study("analyze_cavity_misalignment", {
            "thermal_cavity": data, "thermal_pump_index": 1,
            "errors": [{"uid": "oc", "tilt_t_mrad": .04}], "probe_positions_mm": [0.]}, self.root)
        self.assertEqual(good["result"]["probes"], direct["result"]["probes"])
        with self.assertRaises(ValueError):
            bw.execute_study("analyze_cavity_misalignment", {**params, "thermal_pump_index": -1}, self.root)
        with self.assertRaises(ValueError):
            bw.execute_study("analyze_cavity_misalignment", {**params, "thermal_focal_mm": 10.}, self.root)
        path = Path(run["artifacts"]["inputs"])
        path.write_text(json.dumps({**data, "cavity_length_mm": 90.}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "do not match"):
            bw.execute_study("analyze_cavity_misalignment", params, self.root)

    def test_ambiguous_json_and_nonfinite_literals_rejected_before_simulation(self):
        for text in ('{"x":1,"x":2}', '{"x":{"y":5,"y":0}}', '{"x":NaN}', '{"x":Infinity}', '{"x":1e309}'):
            with self.subTest(payload=text), self.assertRaises(ValueError):
                bw._load_json_arg(self.write("source.json", text))

    def test_matrix_respects_maximum_grid_size(self):
        axes = [{"field": "pump_power_w", "values": list(range(1, 22))},
                {"field": "output_coupler_transmission", "values": [i/100 for i in range(1, 11)]}]
        with self.assertRaises(ValueError):
            batch.StudyMatrixSpec(method="cw_saturated_output", axes=axes)
        axes[0]["values"].pop()
        parsed = batch.StudyMatrixSpec(method="cw_saturated_output", axes=axes)
        self.assertEqual(len(parsed.axes[0].values) * len(parsed.axes[1].values), 200)

    def test_non_finite_metric_must_not_count_as_completed(self):
        study = bw.study_registry()["cw_saturated_output"][0]
        # Inject an upstream numerical fault at the study interface.
        fault = replace(study, compute=lambda _: {"status": "completed", "output_power_w": math.inf})
        with patch.object(bw, "study_registry", return_value={study.name: (fault, "test")}):
            mx = self.sweep()
        self.assertEqual(mx["completed_points"], 0)
        self.assertNotEqual(mx["status"], "completed")
        self.assertIn("output_power_w", str(mx["warnings"]))


if __name__ == "__main__":
    unittest.main()
