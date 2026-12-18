import json
import os
import signal
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from scratchcode.backend import compile_backend, parse_backend
from scratchcode.compiler import CompileError, compile_file
from scratchcode.fullstack import _inject_api_script


BACKEND_SOURCE = '''backend "Test API"
store notes

get listNotes "/api/notes" {
  respond notes
}

post createNote "/api/notes" {
  append request.body to notes
  respond request.body
}

delete clearNotes "/api/notes" {
  clear notes
  respond notes
}

get greet "/api/greet/{name}" {
  respond request.path.name
}

get search "/api/search" {
  respond request.query.q
}
'''


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _get_json(url):
    with urllib.request.urlopen(url, timeout=3) as response:
        return response.status, json.loads(response.read())


class BackendCompilerTests(unittest.TestCase):
    def test_parses_named_routes_request_data_and_memory_stores(self):
        backend = parse_backend(BACKEND_SOURCE)
        self.assertEqual(backend["name"], "Test API")
        self.assertEqual(backend["stores"], ["notes"])
        self.assertEqual(
            [(route["method"], route["name"], route["path"]) for route in backend["routes"]],
            [
                ("GET", "listNotes", "/api/notes"),
                ("POST", "createNote", "/api/notes"),
                ("DELETE", "clearNotes", "/api/notes"),
                ("GET", "greet", "/api/greet/{name}"),
                ("GET", "search", "/api/search"),
            ],
        )

    def test_compiles_backend_to_node_javascript(self):
        generated = compile_backend(BACKEND_SOURCE)
        self.assertIn('method:"POST",name:"createNote"', generated)
        self.assertIn('stores["notes"].push(request.body)', generated)
        self.assertIn("request.params[", generated)
        self.assertIn("request.query[", generated)
        self.assertIn("Access-Control-Allow-Origin", generated)
        if shutil.which("node"):
            with tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "backend.js"
                output.write_text(generated, encoding="utf-8")
                subprocess.run(["node", "--check", str(output)], check=True)

    def test_compile_file_uses_backend_name_for_default_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "api.scb"
            source.write_text(BACKEND_SOURCE, encoding="utf-8")
            previous_directory = Path.cwd()
            try:
                os.chdir(root)
                output = compile_file(source, target="backend")
            finally:
                os.chdir(previous_directory)
            self.assertEqual(output, root / "build" / "target" / "Test_API.js")
            self.assertTrue(output.is_file())

    def test_rejects_invalid_backend_syntax(self):
        invalid_sources = (
            'get route "/api/items" {\n  respond missingStore\n}\n',
            'store items\nget route "/../secret" {\n  respond items\n}\n',
            'store items\nget route "/api/items" {\n  append 1 to unknown\n  respond items\n}\n',
            'store items\nget route "/api/items" {\n  respond items\n  clear items\n}\n',
            'store items\nget route "/api/items" {\n  clear items\n}\n',
            'get one "/api/items" {\n  respond null\n}\nget two "/api/items" {\n  respond null\n}\n',
            'get route "/api/items/{id}" {\n  respond request.path.missing\n}\n',
            'get health "/__scratchcode/health" {\n  respond "custom"\n}\n',
        )
        for source in invalid_sources:
            with self.subTest(source=source):
                with self.assertRaises(CompileError):
                    parse_backend(source)

    def test_api_script_injection_preserves_html_structure(self):
        source = "<!doctype html><html><header>Title</header><body></body></html>"
        injected = _inject_api_script(source)
        self.assertTrue(injected.startswith(
            '<!doctype html><html><head><script src="/__scratchcode/api.js"></script></head>'
        ))
        self.assertIn("<header>Title</header>", injected)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for full-stack integration test")
    def test_fullstack_background_serves_frontend_and_runs_backend_routes(self):
        repository = Path(__file__).parent.parent
        runner = repository / "run-full.sh"
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            backend = project / "backend.scb"
            frontend = project / "frontend.scf"
            backend.write_text(BACKEND_SOURCE, encoding="utf-8")
            frontend.write_text(
                '<!doctype html><html><head><title>Test</title></head>'
                '<body><script>scratchAPI.listNotes()</script></body></html>',
                encoding="utf-8",
            )
            (project / "assets").mkdir()
            (project / "assets" / "hello.txt").write_text("asset", encoding="utf-8")
            (project / "secret.txt").write_text("private", encoding="utf-8")
            try:
                (project / "assets" / "linked-secret.txt").symlink_to(project / "secret.txt")
            except OSError:
                pass
            frontend_port = _free_port()
            backend_port = _free_port()
            while backend_port == frontend_port:
                backend_port = _free_port()
            start = subprocess.run(
                [
                    str(runner), str(backend), str(frontend), "--background",
                    "--frontend-port", str(frontend_port), "--backend-port", str(backend_port),
                ],
                cwd=project,
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(start.returncode, 0, start.stdout + start.stderr)
            try:
                backend_url = f"http://127.0.0.1:{backend_port}"
                frontend_url = f"http://127.0.0.1:{frontend_port}"
                self.assertEqual(_get_json(backend_url + "/api/notes")[1], [])

                request = urllib.request.Request(
                    backend_url + "/api/notes",
                    data=b'{"text":"full-stack works"}',
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=3) as response:
                    self.assertEqual(json.loads(response.read()), {"text": "full-stack works"})
                self.assertEqual(
                    _get_json(backend_url + "/api/notes")[1],
                    [{"text": "full-stack works"}],
                )
                self.assertEqual(_get_json(backend_url + "/api/greet/Ada%20Lovelace")[1], "Ada Lovelace")
                self.assertEqual(_get_json(backend_url + "/api/search?q=hello")[1], "hello")
                bad_json = urllib.request.Request(
                    backend_url + "/api/notes",
                    data=b"not-json",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(bad_json, timeout=3)
                self.assertEqual(error.exception.code, 400)
                self.assertEqual(json.loads(error.exception.read())["error"], "Request body must be valid JSON")
                error.exception.close()
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(backend_url + "/missing", timeout=3)
                self.assertEqual(error.exception.code, 404)
                error.exception.close()

                with urllib.request.urlopen(frontend_url + "/", timeout=3) as response:
                    page = response.read().decode("utf-8")
                self.assertIn('/__scratchcode/api.js', page)
                self.assertIn("scratchAPI.listNotes()", page)
                with urllib.request.urlopen(
                    frontend_url + "/__scratchcode/api.js",
                    timeout=3,
                ) as response:
                    api_script = response.read().decode("utf-8")
                api_test = (
                    "global.window=globalThis;"
                    "global.location={hostname:'127.0.0.1'};"
                    f"eval({json.dumps(api_script)});"
                    "(async()=>{"
                    "const created=await scratchAPI.createNote({text:'named API works'});"
                    "const list=await scratchAPI.listNotes();"
                    "const greet=await scratchAPI.greet({name:'Ada Lovelace'});"
                    "const search=await scratchAPI.search({q:'named'});"
                    "await scratchAPI.clearNotes();"
                    "console.log(JSON.stringify({created,list,greet,search}));"
                    "})().catch(error=>{console.error(error);process.exitCode=1;});"
                )
                api_result = subprocess.run(
                    ["node", "-e", api_test],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(api_result.returncode, 0, api_result.stderr)
                api_data = json.loads(api_result.stdout)
                self.assertEqual(api_data["created"], {"text": "named API works"})
                self.assertEqual(len(api_data["list"]), 2)
                self.assertEqual(api_data["greet"], "Ada Lovelace")
                self.assertEqual(api_data["search"], "named")
                self.assertFalse((project / "build").exists())
                oversized = urllib.request.Request(
                    backend_url + "/api/notes",
                    data=b'"' + b"x" * (1024 * 1024) + b'"',
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(oversized, timeout=5)
                self.assertEqual(error.exception.code, 413)
                self.assertEqual(json.loads(error.exception.read())["error"], "Request body is too large")
                error.exception.close()
                with urllib.request.urlopen(frontend_url + "/assets/hello.txt", timeout=3) as response:
                    self.assertEqual(response.read(), b"asset")
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(frontend_url + "/secret.txt", timeout=3)
                self.assertEqual(error.exception.code, 404)
                error.exception.close()
                if (project / "assets" / "linked-secret.txt").is_symlink():
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        urllib.request.urlopen(
                            frontend_url + "/assets/linked-secret.txt",
                            timeout=3,
                        )
                    self.assertEqual(error.exception.code, 404)
                    error.exception.close()

                stop = subprocess.run(
                    [str(runner), "--stop"],
                    cwd=project,
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(stop.returncode, 0, stop.stdout + stop.stderr)
                self.assertFalse((project / ".scratchcode" / "run-full.pid").exists())
            finally:
                pid_file = project / ".scratchcode" / "run-full.pid"
                if pid_file.exists():
                    subprocess.run(
                        [str(runner), "--stop"],
                        cwd=project,
                        check=False,
                        capture_output=True,
                        timeout=10,
                    )

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for full-stack integration test")
    def test_fullstack_foreground_stops_both_servers_on_interrupt(self):
        repository = Path(__file__).parent.parent
        runner = repository / "run-full.sh"
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            backend = project / "backend.scb"
            frontend = project / "frontend.scf"
            backend.write_text(BACKEND_SOURCE, encoding="utf-8")
            frontend.write_text("<!doctype html><title>Foreground</title>", encoding="utf-8")
            frontend_port = _free_port()
            backend_port = _free_port()
            while backend_port == frontend_port:
                backend_port = _free_port()
            process = subprocess.Popen(
                [
                    str(runner), str(backend), str(frontend),
                    "--frontend-port", str(frontend_port), "--backend-port", str(backend_port),
                ],
                cwd=project,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and process.poll() is None:
                    try:
                        _get_json(f"http://127.0.0.1:{backend_port}/__scratchcode/health")
                        with urllib.request.urlopen(f"http://127.0.0.1:{frontend_port}/", timeout=1):
                            break
                    except (OSError, urllib.error.URLError):
                        time.sleep(0.1)
                else:
                    self.fail("foreground servers did not become ready")
                process.send_signal(signal.SIGINT)
                output, _ = process.communicate(timeout=10)
                self.assertEqual(process.returncode, 0, output)
                with self.assertRaises((OSError, urllib.error.URLError)):
                    urllib.request.urlopen(
                        f"http://127.0.0.1:{backend_port}/__scratchcode/health",
                        timeout=1,
                    )
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.communicate(timeout=10)


if __name__ == "__main__":
    unittest.main()
