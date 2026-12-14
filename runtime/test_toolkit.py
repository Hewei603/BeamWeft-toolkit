"""Validate the full-capability 0.3.0 standalone toolkit via MCP and independent numerical checks."""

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
    "beamweft_license_status", "beamweft_example", "beamweft_run", "beamweft_scan",
    "beamweft_study", "beamweft_chain", "beamweft_render", "beamweft_inspect_package", "beamweft_license_activate",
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
                self.assertIn("properties", schema["schema"])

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


if __name__ == "__main__":
    unittest.main()
