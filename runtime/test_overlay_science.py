"""Reference comparisons for the numerical data *and* plot sent to the renderer."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import beamweft  # noqa: F401 - locate the matching engine checkout
from batch_tools import render_overlay_figure


class OverlayScience(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "measured.csv"
        self.data.write_text("z_mm,radius_um\n0,100\n1,200\n2,300\n", encoding="utf-8")
        self.profile = self.save({"profile": {"z_mm": [0, 1, 2], "w_um": [100, 200, 300]}})
        renderer = patch("batch_tools._render_matplotlib_lines", return_value=("<svg/>", b"png"))
        self.render = renderer.start()
        self.addCleanup(renderer.stop)

    def save(self, obj, name="result.json"):
        path = self.root / name
        path.write_text(json.dumps(obj), encoding="utf-8")
        return path

    def compare(self, **opts):
        return render_overlay_figure(source=self.profile, measured_csv=self.data, **opts)["comparison"]

    def test_micrometre_profile_matches_mm_curve_and_measurements(self):
        other = self.save({"data": {"curve_z_mm": [0, 1, 2], "curve_radius_mm": [.1, .2, .3]}}, "fit.json")
        stats = self.compare(extra_sources=[str(other)])
        self.assertAlmostEqual(stats["rmse"], 0)
        self.assertAlmostEqual(stats["r_squared"], 1)
        self.assertAlmostEqual(stats["mean_ratio"], 1)
        self.assertEqual(stats["y_unit"], "mm")
        figure = self.render.call_args.kwargs
        self.assertIn("(mm)", figure["y_label"])
        for curve in figure["series"]:
            self.assertEqual(curve["y"], figure["scatter"]["y"])

    def test_explicit_paths_use_the_same_units_as_auto_detection(self):
        for x, y in [("z_mm", "w_um"), ("profile.z_mm", "profile.w_um")]:
            with self.subTest(x=x):
                self.assertAlmostEqual(self.compare(sim_x=x, sim_y=y)["rmse"], 0)

    def test_power_vs_radius_scales_axes_independently(self):
        self.save({"rows": [{"pump_w": 2, "w_t_um": 100}, {"pump_w": 4, "w_t_um": 300}]})
        self.data.write_text("pump_mW,radius_um\n3000,220\n", encoding="utf-8")
        stats = self.compare(sim_x="pump_w", sim_y="w_t_um", x_column="pump_mW", y_column="radius_um")
        self.assertAlmostEqual(stats["rmse"], 0.02)
        self.assertAlmostEqual(stats["points"][0]["model_y"], .2)
        self.assertIsNone(stats["r_squared"])

    def test_diameter_is_converted_once_on_each_side(self):
        for tag in ("beam_diameter_um", "光斑直径_um", "D4SigmaX_um", "beamDiameter_um", "beam_D4σX_um"):
            with self.subTest(tag=tag):
                self.save({"profile": {"z_cm": [0, .1, .2], tag: [200, 400, 600]}})
                self.data.write_text(f"z_mm,{tag}\n0,200\n1,400\n2,600\n", encoding="utf-8")
                stats = self.compare(sim_x="z_cm", sim_y=tag)
                self.assertAlmostEqual(stats["rmse"], 0)
                self.assertAlmostEqual(stats["points"][1]["model_y"], .2)

    def test_reject_cross_dimension_plot(self):
        other = self.save({"power_curve": {"pump_w": [0, 1, 2], "output_w": [1, 2, 3]}}, "power.json")
        with self.assertRaisesRegex(ValueError, "incompatible"):
            self.compare(extra_sources=[str(other)])

    def test_refuse_to_score_ambiguous_or_incomplete_curves(self):
        for x, y in [([0, 1, 1, 2], [100, 200, 250, 300]), ([0, 1, 2], [100, None, 300]),
                     ([0, 1, 2, 3], [100, 200, 300])]:
            self.save({"profile": {"z_mm": x, "w_um": y}})
            with self.subTest(y=y), self.assertRaises(ValueError):
                self.compare()

    def test_distinct_sub_nanowatt_points_do_not_collapse(self):
        self.save({"power_curve": {"pump_w": [0, 1e-10], "output_w": [0, 5e-11]}})
        self.data.write_text("pump_W,output_W\n1e-10,5e-11\n", encoding="utf-8")
        self.assertEqual(self.compare()["rmse"], 0)


if __name__ == "__main__":
    unittest.main()
