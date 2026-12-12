"""Unit tests for the Git-tracked/staged public repository boundary scanner and Git hook installer."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_repo_boundary", ROOT / "scripts" / "check_repo_boundary.py"
)
BOUNDARY = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(BOUNDARY)

HOOK_SPEC = importlib.util.spec_from_file_location(
    "install_git_hooks", ROOT / "scripts" / "install_git_hooks.py"
)
HOOKS = importlib.util.module_from_spec(HOOK_SPEC)
assert HOOK_SPEC.loader is not None
HOOK_SPEC.loader.exec_module(HOOKS)


class RepoBoundaryScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-boundary-")
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_repo_templates_cannot_become_a_release(self):
        for name, example in BOUNDARY.SITE_TEMPLATES.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(example), encoding="utf8")
            self.assertEqual([], BOUNDARY.scan_files(self.root, [name]))
            for payload in [{**example, "notes": ["sample"]}, {**example, "entries": [{}]}, {}]:
                path.write_text(json.dumps(payload), encoding="utf8")
                self.assertTrue(BOUNDARY.scan_files(self.root, [name]))
        for name in ["edition.tar.gz", "pdf_volumes.json", "pdf_sources.json", "full.md",
                     "site/data/notes-0123456789abcdefabcd.json"]:
            (self.root / name).write_bytes(b"sample")
            self.assertTrue(BOUNDARY.scan_files(self.root, [name]), name)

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

    def test_index_is_checked_even_if_working_copy_is_clean(self):
        subprocess.run(["git", "init"], cwd=self.root, capture_output=True, check=True)
        bad = self.root / "NOTE.md"
        bad.write_text("1" + "A" * 30, encoding="utf-8")
        subprocess.run(["git", "add", "NOTE.md"], cwd=self.root, check=True)
        bad.write_text("clean", encoding="utf-8")
        self.assertEqual([], BOUNDARY.scan_files(self.root, ["NOTE.md"]))
        self.assertTrue(BOUNDARY.scan_files(self.root, ["NOTE.md"], staged=True))
        bad.unlink()
        self.assertEqual(1, BOUNDARY.main(["--root", str(self.root), "--staged"]))

    def test_private_media_are_denied_by_path(self):
        names = ["site/local/maps/a.webp", "site/assets/photos/a.webp", "site/data/test.local.geojson"]
        for name in names:
            path = self.root / name
            path.parent.mkdir(parents=True)
            path.write_bytes(b"RIFF\xff\x00\x00\x00WEBP")
        self.assertEqual(len(names), len(BOUNDARY.scan_files(self.root, names)))

    def test_staged_scan_catches_newly_staged_leaks_and_hook_installer_works(self) -> None:
        subprocess.run(["git", "init"], cwd=self.root, capture_output=True, check=True)

        ok_doc = self.root / "docs" / "CLEAN.md"
        ok_doc.parent.mkdir(parents=True)
        ok_doc.write_text("# Clean public note\n", encoding="utf-8")
        subprocess.run(["git", "add", "docs/CLEAN.md"], cwd=self.root, capture_output=True, check=True)
        self.assertEqual(0, BOUNDARY.main(["--root", str(self.root), "--staged"]))

        bad_doc = self.root / "docs" / "BAD_STAGED.md"
        bad_doc.write_text("Leaked ID: 1SuItDWiO56enF9khHX2XhAB-l-z9pli2\n", encoding="utf-8")
        # Even before git add, default mode catches unignored untracked leaks
        self.assertEqual(1, BOUNDARY.main(["--root", str(self.root)]))
        subprocess.run(["git", "add", "docs/BAD_STAGED.md"], cwd=self.root, capture_output=True, check=True)
        self.assertEqual(1, BOUNDARY.main(["--root", str(self.root), "--staged"]))
        self.assertEqual(1, BOUNDARY.main(["--root", str(self.root)]))

        hook_path = HOOKS.install_pre_commit_hook(self.root)
        self.assertTrue(hook_path.is_file())
        hook_text = hook_path.read_text(encoding="utf-8")
        self.assertIn("check_repo_boundary.py --staged", hook_text)
        self.assertIn("validate_public.py", hook_text)
        # Re-installing managed hook is idempotent
        self.assertEqual(hook_path, HOOKS.install_pre_commit_hook(self.root))
        # Unmanaged hook requires --force
        hook_path.write_text("#!/usr/bin/env sh\necho custom\n", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            HOOKS.install_pre_commit_hook(self.root)
        HOOKS.install_pre_commit_hook(self.root, force=True)
        self.assertIn(HOOKS.MANAGED_MARKER, hook_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
