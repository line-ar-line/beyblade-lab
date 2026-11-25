"""Standard-library regressions for 建模工具.py; no real CAD generation.

Run from the repository root:
  python -B -m unittest discover -s tests -v

Every fixture lives in a temporary directory. The mocked child process runs
only a tiny Python fixture that writes STEP-like text and a JSON manifest.
"""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock


ENTRY_PATH = Path(__file__).resolve().parents[1] / "建模工具.py"
MODEL = types.ModuleType("portable_model_tool_under_test")
MODEL.__file__ = str(ENTRY_PATH)
sys.modules[MODEL.__name__] = MODEL
# Execute source without creating __pycache__ in a delivered application.
exec(compile(ENTRY_PATH.read_bytes(), str(ENTRY_PATH), "exec"), MODEL.__dict__)

FAMILY_DIRECTORY = "过程资料/自测夹具"
FIXTURE_SCRIPT = f"{FAMILY_DIRECTORY}/scripts/build_fixture.py"
BASE_STEP = "STEP零件库/part1/打印适配基准/fixture.step"
BASE_MANIFEST = f"{FAMILY_DIRECTORY}/validation/bodies.json"
STEP_TEXT = "ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
FIXTURE_SOURCE = '''from pathlib import Path
import json
out = Path(__file__).resolve().parents[1]
root = out.parents[1]
(root / "STEP零件库/part1/打印适配基准/fixture.step").write_text("isolated generated STEP", encoding="utf-8")
(out / "STEP/fixture.step").write_text("generated family STEP", encoding="utf-8")
(out / "STL/fixture.stl").write_text("generated family STL", encoding="utf-8")
(out / "validation/bodies.json").write_text(json.dumps({"generated": True}), encoding="utf-8")
'''


def snapshot(root: Path) -> dict[str, tuple[str, str]]:
    """Include directories and content hashes, so even empty output is visible."""
    result = {}
    for path in root.rglob("*"):
        relative = str(path.relative_to(root))
        result[relative] = ("file", hashlib.sha256(path.read_bytes()).hexdigest()) if path.is_file() else ("directory", "")
    return result


class ModelToolTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="model-tool-regression-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.write(FIXTURE_SCRIPT, FIXTURE_SOURCE)
        self.write(BASE_STEP, STEP_TEXT)
        self.write(BASE_MANIFEST, '{"generated": false, "source": "published-original"}\n')
        self.write("无关输入.txt", "This file must not be copied into the CAD workspace.\n")
        self.family = MODEL.Family(
            label="临时自测家族", script=FIXTURE_SCRIPT,
            inputs=(BASE_STEP, BASE_MANIFEST), arguments=("--fixture-marker",),
            output_folders=(FAMILY_DIRECTORY,), modules=(),
        )
        self.families = mock.patch.dict(MODEL.FAMILIES, {"fixture": self.family}, clear=True)
        self.families.start()
        self.addCleanup(self.families.stop)

    def write(self, relative: str, text: str) -> None:
        destination = self.root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")

    def call_main(self, *arguments: str) -> int:
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            return MODEL.main(["--project-root", str(self.root), *arguments])

    def test_generator_writes_only_to_isolated_library_and_manifest(self):
        original = snapshot(self.root)
        observed = {}

        def fixture_process(command, *, cwd, env, check):
            workspace = Path(cwd).resolve()
            observed["workspace"] = workspace
            self.assertEqual(command, [sys.executable, str(workspace / FIXTURE_SCRIPT), "--fixture-marker"])
            self.assertEqual(workspace.parent, self.root / "建模输出")
            self.assertNotEqual(workspace, self.root)
            self.assertFalse(check)
            self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
            self.assertFalse((workspace / "无关输入.txt").exists())
            # These are precisely the output locations used by the baseline
            # STEP/STL exporters and their validation writers.
            for relative in ("STEP", "STL", "validation", "预览图", ".render_data"):
                self.assertTrue((workspace / FAMILY_DIRECTORY / relative).is_dir(), relative)
            with mock.patch.object(sys, "argv", command[1:]):
                runpy.run_path(command[1], run_name="__main__")
            return subprocess.CompletedProcess(command, 0)

        with mock.patch.object(MODEL.subprocess, "run", side_effect=fixture_process) as child:
            self.assertEqual(self.call_main("--family", "fixture"), 0)
        child.assert_called_once()
        workspace = observed["workspace"]
        self.assertEqual((workspace / BASE_STEP).read_text(encoding="utf-8"), "isolated generated STEP")
        self.assertEqual(json.loads((workspace / BASE_MANIFEST).read_text(encoding="utf-8")), {"generated": True})
        self.assertTrue((workspace / FAMILY_DIRECTORY / "STEP/fixture.step").is_file())
        self.assertTrue((workspace / FAMILY_DIRECTORY / "STL/fixture.stl").is_file())
        provenance = json.loads((workspace / "输入清单.json").read_text(encoding="utf-8"))
        self.assertEqual({entry["path"] for entry in provenance["inputs"]}, set(self.family.files))
        after = snapshot(self.root)
        for relative, state in original.items():
            self.assertEqual(after[relative], state, f"Original input changed: {relative}")
        added = set(after) - set(original)
        self.assertTrue(added)
        self.assertTrue(all(path == "建模输出" or path.startswith("建模输出/") for path in added))

    def test_check_inputs_does_not_write_or_execute_anything(self):
        before = snapshot(self.root)
        with mock.patch.object(MODEL.subprocess, "run") as child, \
             mock.patch.object(MODEL.importlib.util, "find_spec", side_effect=AssertionError("Input checks must not load CAD dependencies")):
            self.assertEqual(self.call_main("--check-inputs"), 0)
        child.assert_not_called()
        self.assertEqual(snapshot(self.root), before)
        self.assertFalse((self.root / "建模输出").exists())

    def test_missing_dependency_does_not_create_an_output_directory(self):
        MODEL.FAMILIES["fixture"] = replace(self.family, modules=("missing_fixture_dependency",))
        before = snapshot(self.root)
        with mock.patch.object(MODEL.importlib.util, "find_spec", return_value=None) as lookup, \
             mock.patch.object(MODEL.subprocess, "run") as child:
            self.assertEqual(self.call_main("--family", "fixture"), 2)
        lookup.assert_called_once_with("missing_fixture_dependency")
        child.assert_not_called()
        self.assertIn("missing_fixture_dependency", self.stderr.getvalue())
        self.assertEqual(snapshot(self.root), before)
        self.assertFalse((self.root / "建模输出").exists())

    def test_no_family_does_not_start_a_default_batch(self):
        before = snapshot(self.root)
        with mock.patch.object(MODEL.subprocess, "run") as child:
            self.assertEqual(self.call_main(), 0)
        child.assert_not_called()
        self.assertIn("fixture", self.stdout.getvalue())
        self.assertEqual(snapshot(self.root), before)


if __name__ == "__main__":
    unittest.main()
