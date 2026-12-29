"""The compact result must retain spatial failure reasons and valid scalar outputs."""
import json
from pathlib import Path
import tempfile
import unittest

import beamweft as bw
from app.workbench.chain_builder import chain_examples, compile_laser_chain


class ChainIssueTest(unittest.TestCase):
    def test_preserve_spatial_issue_and_recover(self):
        graph = compile_laser_chain(chain_examples()["uv_cascade"]).model_dump(mode="json", by_alias=True)
        stage = next(row for row in graph["nodes"] if row["uid"] == "stage02")
        crystal = next(e for e in stage["project"]["system"]["elements"] if e["uid"] == "crystal")
        original = crystal["length_mm"]
        with tempfile.TemporaryDirectory() as output:
            for shortened in (True, False):
                with self.subTest(shortened=shortened):
                    # Keep the fixed observation plane in place while moving the crystal exit.
                    crystal["length_mm"] = original * .875 if shortened else original
                    result = bw.execute_chain(graph, output)
                    run = json.loads(Path(result["artifacts"]["run"]).read_text(encoding="utf-8"))
                    self.assertGreater(result["summary_outputs"]["stage04-receiver"]["peak_power_w"], 0.)
                    self.assertEqual(result["status"], "partial" if shortened else "completed")
                    if shortened:
                        self.assertEqual(run["spatial"]["issues"][0]["uid"], "stage02")
                        self.assertTrue(run["spatial"]["issues"][0]["message"])
                        self.assertEqual(result["spatial"]["receivers"], [])
                    else:
                        self.assertEqual(run["spatial"]["issues"], [])
                        self.assertEqual(result["spatial"]["receivers"][0]["wavelength_nm"], 266.)
                    self.assertEqual(result["spatial"].get("issues"), run["spatial"]["issues"])

