"""Verify transport ZIP coverage, original-byte integrity and completion gates."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "prepare_upload_parts.py"
SPEC = importlib.util.spec_from_file_location("prepare_upload_parts_under_test", SCRIPT)
PARTS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PARTS)


class UploadPartsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="zq-upload-test-")
        self.root = Path(self.temporary.name)
        self.output = self.root / "processed" / "EXAMPLE"
        self.output.mkdir(parents=True)
        self.payloads = {f"images/fixture-{number}.bin": bytes([number]) * 5000 for number in range(6)}

    def tearDown(self):
        self.temporary.cleanup()

    def package(self, bad_image_hash=False):
        assets = [{"path": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                  for name, data in self.payloads.items()]
        if bad_image_hash:
            assets[-1]["sha256"] = "0" * 64
        self.index_bytes = json.dumps({"source_id": "EXAMPLE", "assets": assets, "pages": [], "errors": []}).encode()
        with zipfile.ZipFile(self.output / "images.zip", "w") as archive:
            archive.writestr("image_index.json", self.index_bytes)
            for name, data in self.payloads.items():
                archive.writestr(name, data)
        self.initial_manifest = {
            "source_id": "EXAMPLE", "title": "示例资料", "source_sha256": "1" * 64,
            "status": "done", "parsing_complete": True, "page_count": 1,
            "pages_with_text": 1, "unique_image_count": len(assets), "quality_review_pages": [],
            "outputs": {"images.zip": {"sha256": PARTS.file_sha256(self.output / "images.zip"),
                                        "bytes": (self.output / "images.zip").stat().st_size}},
        }
        (self.output / "manifest.json").write_text(json.dumps(self.initial_manifest), "utf-8")

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), str(self.output), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)

    def test_parts_preserve_every_byte_and_are_repeatable(self):
        self.package()
        original = (self.output / "images.zip").read_bytes()
        result = self.run_cli("--max-file-mb", "0.02")
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads((self.output / "manifest.json").read_text("utf-8"))
        transport = manifest["transport"]
        self.assertEqual(transport["format"], "independent_zip_parts")
        self.assertFalse(transport["canonical_file_uploaded"])
        self.assertGreater(len(transport["parts"]), 1)
        self.assertEqual(manifest["outputs"], self.initial_manifest["outputs"])
        self.assertEqual((self.output / "images.zip").read_bytes(), original)
        seen = set()
        for part in transport["parts"]:
            path = self.output / part["name"]
            self.assertLess(path.stat().st_size, int(0.02 * PARTS.MIB))
            self.assertEqual(PARTS.file_sha256(path), part["sha256"])
            with zipfile.ZipFile(path) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(archive.read("image_index.json"), self.index_bytes)
                image_names = set(archive.namelist()) - {"image_index.json"}
                self.assertEqual(len(image_names), part["image_count"])
                self.assertFalse(seen & image_names)
                for name in image_names:
                    self.assertEqual(archive.read(name), self.payloads[name])
                seen.update(image_names)
        self.assertEqual(seen, set(self.payloads))
        self.assertEqual(self.run_cli("--max-file-mb", "0.02").returncode, 0)
        self.assertEqual(json.loads((self.output / "manifest.json").read_text("utf-8")), manifest)

    def test_corrupt_image_hash_never_commits_transport(self):
        self.package(bad_image_hash=True)
        result = self.run_cli("--max-file-mb", "0.02")
        self.assertEqual(result.returncode, 1)
        self.assertIn("SHA256/size mismatch", result.stderr)
        self.assertEqual(json.loads((self.output / "manifest.json").read_text("utf-8")), self.initial_manifest)
        self.assertEqual(list(self.output.glob("images.part*.zip")), [])

    def test_oversized_single_image_is_not_truncated(self):
        self.payloads = {"images/large.bin": b"original-image-bytes" * 2000}
        self.package()
        result = self.run_cli("--max-file-mb", "0.02")
        self.assertEqual(result.returncode, 1)
        self.assertIn("single image", result.stderr)
        self.assertEqual(json.loads((self.output / "manifest.json").read_text("utf-8")), self.initial_manifest)
        self.assertEqual(list(self.output.glob("images.part*.zip")), [])

    def test_readme_regeneration_describes_actual_parts(self):
        self.package()
        transport = PARTS.prepare_parts(self.output, 0.02)["transport"]
        registry = self.root / "registry.json"
        registry.write_text(json.dumps([{"source_id": "EXAMPLE", "title": "示例资料",
                                        "drive_url": "https://example.invalid/private-source"}]), "utf-8")
        command = [sys.executable, str(ROOT / "scripts" / "prepare_private_package.py"),
                   str(registry), "--processed", str(self.output.parent)]
        for _ in range(2):
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            readme = (self.output / "README.md").read_text("utf-8")
            self.assertIn("同一个空目录", readme)
            self.assertIn("此次不上传这个超限文件", readme)
            for part in transport["parts"]:
                self.assertIn(part["name"], readme)
                self.assertIn(part["sha256"], readme)


if __name__ == "__main__":
    unittest.main()
