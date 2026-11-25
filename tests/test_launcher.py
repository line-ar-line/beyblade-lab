"""Pure standard-library checks: no fixed ports, installs or existing services."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock


HERE = Path(__file__).resolve().parent
LAUNCHER_FILE = HERE.parent / "启动实验室.py"
launcher = types.ModuleType("launcher_under_test")
launcher.__file__ = str(LAUNCHER_FILE)
exec(compile(LAUNCHER_FILE.read_text(encoding="utf-8"), str(LAUNCHER_FILE), "exec"), launcher.__dict__)


class SourceAndReleaseMessages(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix=".launcher-message-test-", dir=HERE)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "源码 目录"
        self.app = self.root / "陀螺实验室"
        self.dist = self.app / "dist"
        self.app.mkdir(parents=True)
        for name, value in (("ROOT", self.root), ("APP", self.app), ("DIST", self.dist)):
            patch = mock.patch.object(launcher, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def message(self):
        with mock.patch.object(launcher.subprocess, "Popen") as popen, \
             mock.patch.object(launcher.subprocess, "run") as run:
            with self.assertRaises(launcher.LauncherError) as caught:
                launcher.ensure_files()
        popen.assert_not_called()
        run.assert_not_called()
        return str(caught.exception)

    def test_source_without_dist_explains_build_and_preview_commands(self):
        (self.app / "package.json").write_text("{}", encoding="utf-8")
        message = self.message()
        self.assertIn("检测到源码目录", message)
        self.assertIn("Node.js 22", message)
        self.assertIn("pnpm install --frozen-lockfile", message)
        self.assertIn("pnpm build", message)
        self.assertIn(launcher.command_text(sys.executable, self.root / "启动实验室.py", "--preview-only"), message)
        self.assertNotIn("请完整解压ZIP", message)

    def test_built_dist_without_wasm_keeps_missing_release_file_message(self):
        (self.app / "package.json").write_text("{}", encoding="utf-8")
        (self.dist / "vendor").mkdir(parents=True)
        for name in ("index.html", "catalog.json", "step-worker.js", "vendor/occt-import-js.js"):
            (self.dist / name).write_text("fixture", encoding="utf-8")
        message = self.message()
        self.assertIn("请完整解压ZIP", message)
        self.assertIn("occt-import-js.wasm", message)
        self.assertNotIn("检测到源码目录", message)

    def test_incomplete_zip_without_source_keeps_missing_file_message(self):
        message = self.message()
        self.assertIn("请完整解压ZIP", message)
        self.assertIn("index.html", message)
        self.assertNotIn("pnpm build", message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
