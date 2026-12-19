import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from contextlib import redirect_stdout
from io import StringIO

from scratchcode import cli
from scratchcode.compiler import CompileError, compile_file
from scratchcode.scj import compile_scj


class ScjTests(unittest.TestCase):
    def test_scj_generates_java_with_entry_point_and_control_flow(self):
        source = (
            "class Demo {\n"
            "  main() {\n"
            '    let message = "true"\n'
            "    var score = 0\n"
            "    repeat (3) {\n"
            "      score++\n"
            "    }\n"
            "    if (score == 3 && !false) {\n"
            "      println(message)\n"
            "    } else {\n"
            '      print("no")\n'
            "    }\n"
            "  }\n"
            "}\n"
        )

        class_name, java_source = compile_scj(source)

        self.assertEqual(class_name, "Demo")
        self.assertIn("public static void main(String[] args)", java_source)
        self.assertIn('var message = "true";', java_source)
        self.assertIn("for (int __scj_loop_1 = 0;", java_source)
        self.assertIn("if (((score == 3) && (!false)))", java_source)
        self.assertIn("System.out.println(message);", java_source)
        self.assertIn("System.out.print(\"no\");", java_source)

    @unittest.skipUnless(
        shutil.which("javac") and shutil.which("jar") and shutil.which("java"),
        "A Java JDK is required for executable JAR test",
    )
    def test_scj_compiles_and_runs_as_a_jar(self):
        source = (
            "class MiniApp {\n"
            "  main() {\n"
            '    let label = "true"\n'
            "    var score = 0\n"
            "    repeat (3) {\n"
            "      score = score + 1\n"
            "    }\n"
            "    if (score == 3 && !false) {\n"
            '      println(label + " " + score)\n'
            "    } else {\n"
            '      println("wrong")\n'
            "    }\n"
            "  }\n"
            "}\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "app.scj"
            source_path.write_text(source, encoding="utf-8")
            java_path = compile_file(source_path, root / "MiniApp.java", target="java")
            jar_path = compile_file(source_path, root / "app.jar", target="jar")
            java_source = java_path.read_text(encoding="utf-8")
            result = subprocess.run(
                ["java", "-jar", str(jar_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        self.assertIn("public class MiniApp", java_source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "true 3")

    @unittest.skipUnless(
        shutil.which("javac") and shutil.which("jar") and shutil.which("java"),
        "A Java JDK is required for executable JAR test",
    )
    def test_scj_project_compiles_all_sources_into_one_jar(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "projects" / "MultiFile"
            project.mkdir(parents=True)
            (project / "Main.scj").write_text(
                'class Main {\n  main() {\n    println("project main")\n  }\n}\n',
                encoding="utf-8",
            )
            (project / "Other.scj").write_text(
                'class Other {\n  main() {\n    println("other class")\n  }\n}\n',
                encoding="utf-8",
            )
            jar_path = project.parent / "MultiFile.jar"

            compiled = compile_file(project, jar_path, target="jar")
            main_result = subprocess.run(
                ["java", "-jar", str(compiled)],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            other_result = subprocess.run(
                ["java", "-cp", str(compiled), "Other"],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        self.assertEqual(main_result.returncode, 0, main_result.stderr)
        self.assertEqual(main_result.stdout.strip(), "project main")
        self.assertEqual(other_result.returncode, 0, other_result.stderr)
        self.assertEqual(other_result.stdout.strip(), "other class")

    def test_scj_project_requires_main_class_for_multiple_files(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            for name in ("One", "Two"):
                (project / f"{name}.scj").write_text(
                    f"class {name} {{\n  main() {{\n  }}\n}}\n",
                    encoding="utf-8",
                )

            with self.assertRaisesRegex(CompileError, "need a Main.scj"):
                compile_file(project, project.parent / "project.jar", target="jar")

    def test_scj_rejects_unknown_syntax_and_wrong_output_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "demo.scj"
            source_path.write_text(
                "class Demo {\n  main() {\n    teleport()\n  }\n}\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(CompileError, "unknown .scj statement"):
                compile_file(source_path, root / "Demo.java", target="java")

            source_path.write_text("class Demo {\n  main() {\n  }\n}\n", encoding="utf-8")
            with self.assertRaisesRegex(CompileError, "filename must match"):
                compile_file(source_path, root / "Wrong.java", target="java")

    def test_cli_defaults_scj_sources_to_java_output(self):
        with (
            mock.patch.object(cli, "compile_file", return_value=Path("Demo.java")) as compile_mock,
            redirect_stdout(StringIO()),
        ):
            result = cli.main(["Demo.scj"])

        self.assertEqual(result, 0)
        compile_mock.assert_called_once_with(Path("Demo.scj"), None, target="java")

    def test_cli_defaults_scj_project_folders_to_jar(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            with (
                mock.patch.object(cli, "compile_file", return_value=Path("Project.jar")) as compile_mock,
                redirect_stdout(StringIO()),
            ):
                result = cli.main([str(project)])

        self.assertEqual(result, 0)
        compile_mock.assert_called_once_with(project, None, target="jar")


if __name__ == "__main__":
    unittest.main()
