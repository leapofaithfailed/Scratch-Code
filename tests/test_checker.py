import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CHECK_SCRIPT = ROOT / "check.sh"


class CheckerTests(unittest.TestCase):
    def test_check_script_finds_scratch_and_backend_files_without_building(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            (workspace / "game.sc").write_text(
                'project "Checked Game"\nsprite Cat {\n  when flag {\n    move 1\n  }\n}\n',
                encoding="utf-8",
            )
            (workspace / "api.scb").write_text(
                'backend "Checked API"\nget status "/status" {\n  respond "ok"\n}\n',
                encoding="utf-8",
            )
            (workspace / "hello.scj").write_text(
                'class Hello {\n  main() {\n    println("checked")\n  }\n}\n',
                encoding="utf-8",
            )
            build_directory = workspace / "build"
            build_directory.mkdir()
            (build_directory / "invalid.sc").write_text("not valid syntax\n", encoding="utf-8")

            result = subprocess.run(
                [str(CHECK_SCRIPT)],
                cwd=workspace,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Checked 3 file(s): all passed.", result.stdout)
            self.assertNotIn("invalid.sc", result.stdout)
            self.assertFalse((workspace / "build" / "target").exists())

    def test_check_script_reports_invalid_sources_and_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            valid = workspace / "valid.sc"
            invalid = workspace / "invalid.sc"
            valid.write_text('project "Good"\n', encoding="utf-8")
            invalid.write_text("sprite Cat {\n  move\n}\n", encoding="utf-8")

            result = subprocess.run(
                [str(CHECK_SCRIPT), str(valid), str(invalid)],
                cwd=workspace,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn("OK   ", result.stdout)
            self.assertIn(f"FAIL {invalid}: line 2:", result.stderr)
            self.assertIn("1 failed.", result.stdout)
            self.assertFalse((workspace / "build").exists())

    def test_check_script_can_validate_a_selected_web_target(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "game.sc"
            source.write_text(
                'project "Web Only"\nsprite Cat {\n'
                '  when flag {\n    say answer\n  }\n}\n',
                encoding="utf-8",
            )

            result = subprocess.run(
                [str(CHECK_SCRIPT), "--target", "html", str(source)],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn("not available in a browser project", result.stderr)
            self.assertFalse((Path(directory) / "build").exists())

    def test_check_script_validates_minecraft_plugin_syntax_without_api_jar(self):
        source = ROOT / "examples" / "minecraft" / "WelcomePlugin.scj"
        for arguments in ([str(source)], ["--target", "minecraft", str(source)]):
            result = subprocess.run(
                [str(CHECK_SCRIPT), *arguments],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("OK   ", result.stdout)
            self.assertIn("(minecraft)", result.stdout)


if __name__ == "__main__":
    unittest.main()
