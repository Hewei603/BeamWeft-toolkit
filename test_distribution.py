"""Regression checks for the public product page and its private installer delivery."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import distribute


class StaticReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="toolkit publish ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        assets = self.source / "site" / "assets"
        assets.mkdir(parents=True)
        (assets / "demo.svg").write_text("<svg/>")
        for name in ("index.html", "site.css", "site.js"):
            (self.source / "site" / name).write_text("test")
        (self.source / "site" / "index.html").write_text("<html><head></head><body></body></html>")
        (self.source / "VERSION").write_text("test.1")
        (self.source / "install-agent.ps1").write_bytes((distribute.HERE / "install-agent.ps1").read_bytes())
        self.addCleanup(patch.stopall)
        patch.object(distribute, "HERE", self.source).start()
        self.archive = self.root / distribute.ARCHIVE
        with ZipFile(self.archive, "w") as z:
            z.writestr("__main__.py", "")
            z.writestr("payload/VERSION", "test.1")
            z.writestr("payload/skills/beamweft/SKILL.md", "")

    def test_public_page_can_be_hosted_anywhere_with_no_binaries_and_no_engine(self):
        with patch.object(distribute, "build_archive", side_effect=AssertionError("public listing needs no core")):
            output = distribute.export_release(self.root / "public", purchase_url="https://shop.example/lab?id=2",
                                                price_label="Test price")
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["delivery"], "public")
        self.assertEqual(manifest["price_label"], "Test price")
        self.assertEqual(manifest["purchase_url"], "https://shop.example/lab?id=2")
        self.assertIsNone(manifest["public_url"])
        self.assertIsNone(manifest["download_url"])
        self.assertTrue(all(host["command"].startswith("py -3 .\\BeamWeft-Agent.pyz") for host in manifest["hosts"]))
        self.assertFalse((output / distribute.ARCHIVE).exists())
        self.assertFalse((output / "install").exists())
        self.assertTrue((output / "assets" / "demo.svg").is_file())
        html = (output / "index.html").read_text()
        self.assertIn('property="og:image" content="./assets/optics.webp"', html)
        self.assertNotIn('rel="canonical"', html)
        canonical = "https://science.example/a/"
        fixed = distribute.export_release(self.root / "canonical", canonical)
        html = (fixed / "index.html").read_text()
        self.assertIn(f'rel="canonical" href="{canonical}"', html)
        self.assertIn(f'property="og:url" content="{canonical}"', html)
        self.assertIn(canonical + "assets/optics.webp", html)
        with self.assertRaises(ValueError):
            distribute.export_release(output, include_installer=True, installer=self.archive)
        self.assertFalse((output / distribute.ARCHIVE).exists())

    def test_online_installer_is_independent_of_checkout(self):
        cdn = "https://cdn.example/author's/BeamWeft-Agent.pyz?version=2"
        digest = "41" * 32
        for index, checkout in enumerate((None, "https://shop.example/buy")):
            output = distribute.export_release(self.root / str(index), installer_url=cdn,
                                                installer_sha256=digest, purchase_url=checkout)
            manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["download_url"], cdn)
            self.assertEqual(manifest["purchase_url"], checkout)
            self.assertEqual(manifest["sha256"], digest)
            self.assertFalse((output / distribute.ARCHIVE).exists())
            for host in manifest["hosts"]:
                self.assertIn("author''s", host["command"])
                self.assertIn(digest, host["command"])
                self.assertIn("Get-FileHash", host["command"])
                self.assertIn("--agent ", host["command"])
        for url, sha in ((cdn, "bad-hash"), (None, digest), ("http://store.example/setup.pyz", digest)):
            with self.subTest(url=url, sha=sha), self.assertRaises(ValueError):
                distribute.export_release(self.root / "invalid", installer_url=url, installer_sha256=sha)

    def test_delivery_script_matches_standalone_installer_and_site_prefix(self):
        url = "https://optics.example/products/a student's toolkit/"
        with patch.object(distribute, "build_archive", side_effect=AssertionError("using supplied installer")):
            output = distribute.export_release(self.root / "private", url, include_installer=True, installer=self.archive)
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        base = "https://optics.example/products/a%20student%27s%20toolkit/"
        self.assertEqual(manifest["public_url"], base)
        self.assertEqual(manifest["sha256"], hashlib.sha256(self.archive.read_bytes()).hexdigest())
        self.assertEqual((output / distribute.ARCHIVE).read_bytes(), self.archive.read_bytes())
        for host in manifest["hosts"]:
            target = "other" if host["id"] == "generic" else host["id"]
            filename = f"install/{target}.ps1"
            script = (output / filename).read_text(encoding="ascii")
            self.assertIn(base + filename, host["command"])
            self.assertIn(base + distribute.ARCHIVE, script)
            self.assertIn(manifest["sha256"], script)
            self.assertIn(f"$agent = '{target}'", script)
            self.assertNotIn("--noproxy", script)
            self.assertNotIn("--noproxy", host["command"])

    def test_private_artifacts_require_an_https_location_and_matching_version(self):
        for url in (None, "http://example.com/x", "https://user:password@example.com/x", "https://a.com/%2e%2e/o",
                    "https://a.com/p?a=b", "https://a.com/x#download"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                distribute.export_release(self.root / "invalid", url, include_installer=True, installer=self.archive)
        (self.source / "VERSION").write_text("test.2")
        with self.assertRaisesRegex(ValueError, "version differs"):
            distribute.export_release(self.root / "mismatch", "https://a.com/x", include_installer=True, installer=self.archive)
        self.assertFalse((self.root / "mismatch").exists())


if __name__ == "__main__":
    unittest.main()
