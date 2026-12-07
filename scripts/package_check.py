"""Package contract tests; real installer installation is a separate release check."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from app.core.self_update import create_manifest, digest
from app.version import APP_VERSION
import package_release as packaging


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="arcquill_package_")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "source"
        (self.source / "_internal").mkdir(parents=True)
        (self.source / "ArcQuill.exe").write_bytes(b"fixture exe")
        (self.source / "_internal/python313.dll").write_bytes(b"fixture runtime")
        create_manifest(self.source, APP_VERSION)
        self.compiler = self.base / "ISCC.exe"
        self.compiler.touch()
        self.output = self.base / "output"

    def compile_fixture(self, command, **kwargs):
        options = dict(arg[2:].split("=", 1) for arg in command[1:] if arg.startswith("/D"))
        stage = Path(options["SourceDir"])
        self.assertNotEqual(stage, self.source)
        self.assertFalse((stage / "selfcheck_result.txt").exists())
        self.assertFalse((stage / "_internal/unexpected.dll").exists())
        self.assertEqual((stage / "ArcQuill.exe").read_bytes(), b"fixture exe")
        self.assertEqual(options["RegistrationId"], "ArcQuill.Test")
        target = Path(options["PackageDir"]) / (options["PackageName"] + ".exe")
        target.write_bytes(b"fixture installer")

    def test_both_downloads_use_manifest_and_checksum(self):
        (self.source / "selfcheck_result.txt").write_bytes(b"local only")
        (self.source / "_internal/unexpected.dll").write_bytes(b"not owned by manifest")
        with patch.object(packaging.subprocess, "run", side_effect=self.compile_fixture):
            result = packaging.package(self.source, self.output, self.compiler, "preview", "ArcQuill.Test")
        self.assertEqual(len(result["artifacts"]), 2)
        for name, info in result["artifacts"].items():
            self.assertEqual(info["sha256"], digest(self.output / name))
        archive = next(self.output.glob("*.zip"))
        with zipfile.ZipFile(archive) as source:
            self.assertEqual(set(source.namelist()),
                             {"ArcQuill.exe", "_internal/python313.dll", "update-manifest.json"})
        self.assertFalse(list(self.output.glob("installer-input-*")))

    def test_existing_release_file_is_not_overwritten(self):
        self.output.mkdir()
        existing = self.output / f"ArcQuill-v{APP_VERSION}-setup.exe"
        existing.write_bytes(b"existing release")
        with self.assertRaises(FileExistsError), patch.object(packaging.subprocess, "run") as compiler:
            packaging.package(self.source, self.output, self.compiler)
        compiler.assert_not_called()
        self.assertEqual(existing.read_bytes(), b"existing release")

    def test_stale_build_version_is_rejected(self):
        create_manifest(self.source, "0.0.1")
        with self.assertRaises(ValueError):
            packaging.package(self.source, self.output, self.compiler)
        self.assertFalse(self.output.exists())

    def test_modified_program_rejected_before_compiler(self):
        (self.source / "ArcQuill.exe").write_bytes(b"changed since build")
        with patch.object(packaging.subprocess, "run") as compiler, self.assertRaises(ValueError):
            packaging.package(self.source, self.output, self.compiler)
        compiler.assert_not_called()

    def test_compiler_failure_cleans_staging(self):
        with patch.object(packaging.subprocess, "run", side_effect=RuntimeError("compiler failed")):
            with self.assertRaises(RuntimeError):
                packaging.package(self.source, self.output, self.compiler)
        self.assertFalse(list(self.output.glob("installer-input-*")))
        self.assertFalse(list(self.output.glob("*SHA256SUMS*")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
