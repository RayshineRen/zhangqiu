"""Unit tests for the Git-tracked public repository boundary scanner."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_repo_boundary", ROOT / "scripts" / "check_repo_boundary.py"
)
BOUNDARY = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(BOUNDARY)


class RepoBoundaryScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-boundary-")
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_clean_tracked_files_pass(self) -> None:
        doc = self.root / "docs" / "NOTE.md"
        doc.parent.mkdir(parents=True)
        doc.write_text("# 公开说明\n引用卷 `10-zhangqiu-wenshi-jicui-xia`。\n", encoding="utf-8")
        self.assertEqual([], BOUNDARY.scan_files(self.root, ["docs/NOTE.md"]))

    def test_rejects_private_paths_local_json_and_drive_ids(self) -> None:
        priv = self.root / "data" / "private" / "note.md"
        priv.parent.mkdir(parents=True)
        priv.write_text("secret", encoding="utf-8")

        loc = self.root / "site" / "data" / "catalog.local.json"
        loc.parent.mkdir(parents=True)
        loc.write_text("{}", encoding="utf-8")

        leaked_doc = self.root / "docs" / "LEAK.md"
        leaked_doc.parent.mkdir(parents=True)
        leaked_doc.write_text(
            "Drive link id 1SuItDWiO56enF9khHX2XhAB-l-z9pli2 and z-library.sk\n",
            encoding="utf-8",
        )

        errors = BOUNDARY.scan_files(
            self.root,
            [
                "data/private/note.md",
                "site/data/catalog.local.json",
                "docs/LEAK.md",
            ],
        )
        self.assertTrue(any("forbidden private directory" in e for e in errors), errors)
        self.assertTrue(any("forbidden private/binary file suffix" in e for e in errors), errors)
        self.assertTrue(any("Google Drive file ID" in e for e in errors), errors)
        self.assertTrue(any("private ebook source marker" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
