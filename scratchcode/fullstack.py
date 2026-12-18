import argparse
import json
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .backend import compile_backend, parse_backend
from .compiler import CompileError


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="run-full.sh",
        description="Run a .scb backend and .scf frontend together without build files.",
    )
    parser.add_argument("backend", nargs="?", type=Path, help="backend source (.scb)")
    parser.add_argument("frontend", nargs="?", type=Path, help="frontend page (.scf)")
    parser.add_argument("--backend-port", type=int, default=4174)
    parser.add_argument("--frontend-port", type=int, default=4173)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--background", action="store_true", help="run in background and save local logs")
    parser.add_argument("--stop", action="store_true", help="stop this project's background servers")
    parser.add_argument("--_serve", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.stop:
        if args.backend or args.frontend or args.background:
            parser.error("--stop cannot be combined with source files or --background")
        return stop_background(Path.cwd())
    if not args.backend or not args.frontend:
        parser.error("provide both a .scb backend and a .scf frontend")
    if args.backend.suffix.lower() != ".scb":
        parser.error("backend source must have a .scb extension")
    if args.frontend.suffix.lower() != ".scf":
        parser.error("frontend source must have a .scf extension")
    if not (1 <= args.backend_port <= 65535 and 1 <= args.frontend_port <= 65535):
        parser.error("ports must be between 1 and 65535")
    if args.backend_port == args.frontend_port:
        parser.error("backend and frontend need different ports")

    backend_path = args.backend.resolve()
    frontend_path = args.frontend.resolve()
    try:
        backend_source = backend_path.read_text(encoding="utf-8")
        frontend_source = frontend_path.read_text(encoding="utf-8")
        backend = parse_backend(backend_source)
        if not frontend_source.strip():
            raise CompileError(f"frontend file '{frontend_path}' is empty")
        node = shutil.which("node")
        if not node:
            raise CompileError("Node.js is required to run the .scb backend")
        if args.background and not args._serve:
            return start_background(args, backend_path, frontend_path)
        return serve_fullstack(
            args,
            frontend_path,
            backend,
            backend_source,
            frontend_source,
            node,
        )
    except (CompileError, OSError, UnicodeError) as exc:
        print(f"scratchcode: {exc}", file=sys.stderr)
        return 1


def serve_fullstack(args, frontend_path, backend, backend_source, frontend_source, node):
    project_root = frontend_path.parent
    backend_script = compile_backend(backend_source)
    api_script = _api_script(backend, args.backend_port)
    handler = _frontend_handler(project_root, frontend_source, api_script)
    server = ThreadingHTTPServer((args.host, args.frontend_port), handler)
    server.daemon_threads = True
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    environment = os.environ.copy()
    environment["SCRATCHCODE_BACKEND_PORT"] = str(args.backend_port)
    environment["SCRATCHCODE_HOST"] = args.host
    backend_process = None
    stopping = threading.Event()
    previous_sigterm = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, lambda _signum, _frame: stopping.set())
    try:
        backend_process = subprocess.Popen(
            [node, "-"],
            cwd=project_root,
            env=environment,
            stdin=subprocess.PIPE,
        )
        try:
            backend_process.stdin.write(backend_script.encode("utf-8"))
            backend_process.stdin.close()
        except (BrokenPipeError, OSError):
            return backend_process.wait() or 1
        print(f"Frontend: http://{_display_host(args.host)}:{args.frontend_port}/", flush=True)
        print(f"Backend:  http://{_display_host(args.host)}:{args.backend_port}/", flush=True)
        if args._serve:
            print(f"Full-stack server for {backend['name']} is ready.", flush=True)
        while not stopping.wait(0.25):
            exit_code = backend_process.poll()
            if exit_code is not None:
                print(f"scratchcode: backend server exited with status {exit_code}", file=sys.stderr)
                return exit_code or 1
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        server.shutdown()
        server.server_close()
        if server_thread:
            server_thread.join(timeout=2)
        if backend_process and backend_process.poll() is None:
            backend_process.terminate()
            try:
                backend_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                backend_process.kill()
                backend_process.wait()
        signal.signal(signal.SIGTERM, previous_sigterm)


def start_background(args, backend_path, frontend_path):
    project_root = frontend_path.parent
    state_directory = project_root / ".scratchcode"
    state_directory.mkdir(exist_ok=True)
    pid_file = state_directory / "run-full.pid"
    log_file = state_directory / "run-full.log"
    existing_pid = _read_pid(pid_file)
    if existing_pid and _process_is_fullstack(existing_pid, project_root):
        print(f"scratchcode: background server already running (pid {existing_pid})", file=sys.stderr)
        return 1
    if pid_file.exists():
        pid_file.unlink()

    command = [
        sys.executable,
        "-m",
        "scratchcode.fullstack",
        str(backend_path),
        str(frontend_path),
        "--backend-port",
        str(args.backend_port),
        "--frontend-port",
        str(args.frontend_port),
        "--host",
        args.host,
        "--_serve",
    ]
    environment = os.environ.copy()
    package_root = str(Path(__file__).resolve().parent.parent)
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (package_root, environment.get("PYTHONPATH", "")) if value
    )
    try:
        with log_file.open("ab") as log:
            process = subprocess.Popen(
                command,
                cwd=project_root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
    except OSError as exc:
        print(f"scratchcode: could not start background servers: {exc}", file=sys.stderr)
        return 1
    pid_file.write_text(str(process.pid) + "\n", encoding="ascii")
    if not _wait_until_ready(process, args.host, args.backend_port, args.frontend_port, timeout=10):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if pid_file.exists():
            pid_file.unlink()
        try:
            with log_file.open("rb") as log:
                details = log.read()[-4000:].decode("utf-8", errors="replace")
        except OSError:
            details = ""
        print("scratchcode: background servers did not become ready.", file=sys.stderr)
        if details:
            print(details, file=sys.stderr, end="" if details.endswith("\n") else "\n")
        return 1
    print(f"Frontend: http://{_display_host(args.host)}:{args.frontend_port}/")
    print(f"Backend:  http://{_display_host(args.host)}:{args.backend_port}/")
    print(f"Background process: {process.pid}")
    print(f"Logs: {log_file}")
    print("Stop with: ./run-full.sh --stop")
    return 0


def stop_background(project_root):
    pid_file = project_root / ".scratchcode" / "run-full.pid"
    pid = _read_pid(pid_file)
    if not pid:
        print("scratchcode: no background server is recorded for this project", file=sys.stderr)
        return 1
    if not _process_is_fullstack(pid, project_root):
        if _pid_exists(pid):
            print(
                f"scratchcode: refusing to stop pid {pid}; it is not a ScratchCode full-stack server",
                file=sys.stderr,
            )
            return 1
        pid_file.unlink(missing_ok=True)
        print("scratchcode: removed a stale background-server record")
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as exc:
        print(f"scratchcode: could not stop background server {pid}: {exc}", file=sys.stderr)
        return 1
    for _ in range(50):
        if not _pid_exists(pid):
            pid_file.unlink(missing_ok=True)
            print("Stopped the ScratchCode full-stack server.")
            return 0
        time.sleep(0.1)
    print(f"scratchcode: background server {pid} did not stop in time", file=sys.stderr)
    return 1


def _frontend_handler(project_root, frontend_source, api_script):
    class FrontendHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._serve(head_only=False)

        def do_HEAD(self):
            self._serve(head_only=True)

        def _serve(self, head_only):
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                page = _inject_api_script(frontend_source)
                self._send(200, "text/html; charset=utf-8", page.encode("utf-8"), head_only)
                return
            if path == "/__scratchcode/api.js":
                self._send(
                    200,
                    "text/javascript; charset=utf-8",
                    api_script.encode("utf-8"),
                    head_only,
                )
                return
            if path == "/__scratchcode/health":
                self._send(200, "application/json; charset=utf-8", b'{"status":"ok"}', head_only)
                return
            if path.startswith("/assets/"):
                self._serve_asset(path, head_only)
                return
            self._send(404, "text/plain; charset=utf-8", b"Not found", head_only)

        def _serve_asset(self, path, head_only):
            relative = Path(unquote(path).removeprefix("/"))
            resolved_root = project_root.resolve()
            asset_root = (resolved_root / "assets").resolve()
            candidate = (resolved_root / relative).resolve()
            if (
                resolved_root not in asset_root.parents
                or asset_root not in candidate.parents
                or not candidate.is_file()
            ):
                self._send(404, "text/plain; charset=utf-8", b"Not found", head_only)
                return
            try:
                data = candidate.read_bytes()
            except OSError:
                self._send(404, "text/plain; charset=utf-8", b"Not found", head_only)
                return
            content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
            self._send(200, content_type, data, head_only)

        def _send(self, status, content_type, body, head_only):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if not head_only:
                self.wfile.write(body)

        def log_message(self, format_string, *values):
            print(f"[frontend] {self.address_string()} {format_string % values}", flush=True)

    return FrontendHandler


def _api_script(backend, backend_port):
    routes = [
        {"name": route["name"], "method": route["method"], "path": route["path"]}
        for route in backend["routes"]
    ]
    route_data = json.dumps(routes, ensure_ascii=False, separators=(",", ":"))
    return f'''(() => {{
  const base="http://"+location.hostname+":"+{backend_port};
  const api=Object.create(null);
  const routes={route_data};
  for(const route of routes) {{
    api[route.name]=async(input={{}})=>{{
      const values=input&&typeof input==="object"?{{...input}}:{{}};
      const path=route.path.replace(/\\{{([A-Za-z_]\\w*)\\}}/g,(_match,key)=>{{
        if(values[key]===undefined)throw new Error("Missing path value: "+key);
        const value=encodeURIComponent(values[key]);
        delete values[key];
        return value;
      }});
      const options={{method:route.method,headers:{{}}}};
      let suffix="";
      if(route.method==="GET"||route.method==="DELETE") {{
        const query=new URLSearchParams();
        for(const [key,value] of Object.entries(values)) {{
          if(value!==undefined&&value!==null)query.set(key,String(value));
        }}
        const encoded=query.toString();
        if(encoded)suffix="?"+encoded;
      }} else {{
        options.headers["Content-Type"]="application/json";
        options.body=JSON.stringify(input??{{}});
      }}
      const response=await fetch(base+path+suffix,options);
      const result=await response.json();
      if(!response.ok)throw new Error(result.error||("Backend returned "+response.status));
      return result;
    }};
  }}
  window.scratchAPI=api;
}})();
'''


def _inject_api_script(source):
    tag = '<script src="/__scratchcode/api.js"></script>'
    head = re.search(r"<head(?:\s[^>]*)?>", source, re.IGNORECASE)
    if head:
        return source[:head.end()] + tag + source[head.end():]
    html_tag = re.search(r"<html(?:\s[^>]*)?>", source, re.IGNORECASE)
    if html_tag:
        insertion = "<head>" + tag + "</head>"
        return source[:html_tag.end()] + insertion + source[html_tag.end():]
    doctype = re.search(r"<!doctype[^>]*>", source, re.IGNORECASE)
    if doctype:
        return source[:doctype.end()] + tag + source[doctype.end():]
    return tag + source


def _wait_until_ready(process, host, backend_port, frontend_port, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        if (
            _http_ready(host, backend_port, "/__scratchcode/health")
            and _http_ready(host, frontend_port, "/__scratchcode/health")
        ):
            return True
        time.sleep(0.1)
    return False


def _http_ready(host, port, path):
    request = urllib.request.Request(
        f"http://{_url_host(host)}:{port}{path}",
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=0.25) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def _read_pid(path):
    try:
        value = path.read_text(encoding="ascii").strip()
        return int(value) if value.isdigit() else None
    except (OSError, ValueError):
        return None


def _process_is_fullstack(pid, project_root):
    command_path = Path(f"/proc/{pid}/cmdline")
    try:
        command = command_path.read_bytes().replace(b"\0", b" ").decode("utf-8", errors="replace")
    except OSError:
        try:
            result = subprocess.run(
                ["ps", "-p", str(pid), "-o", "command="],
                check=False,
                capture_output=True,
                text=True,
                timeout=2,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        if result.returncode:
            return False
        command = result.stdout
    return (
        "scratchcode.fullstack" in command
        and "--_serve" in command
        and str(project_root.resolve()) in command
    )


def _pid_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _url_host(host):
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


def _display_host(host):
    return "localhost" if host == "127.0.0.1" else host


if __name__ == "__main__":
    raise SystemExit(main())
