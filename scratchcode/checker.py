import argparse
import os
import sys
from pathlib import Path

from .compiler import CompileError, _parse_source, compile_source


_EXCLUDED_DIRECTORIES = {".git", ".venv", "__pycache__", "build", "node_modules", "venv"}
_SC_TARGETS = ("scratch", "html", "js", "discord")


def _find_sources(root):
    sources = []
    for current, directories, filenames in os.walk(root):
        directories[:] = sorted(
            name for name in directories if name not in _EXCLUDED_DIRECTORIES
        )
        sources.extend(
            Path(current) / name
            for name in filenames
            if Path(name).suffix.lower() in (".sc", ".scb")
        )
    return sorted(sources)


def check_source(path, target=None):
    path = Path(path)
    source = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix == ".scb":
        from .backend import compile_backend

        compile_backend(source)
        return "backend"
    if suffix != ".sc":
        raise CompileError("syntax checking supports .sc and .scb files")

    if target is None:
        root = _parse_source(source)
        target = "discord" if any(node["kind"] == "bot" for node in root) else "scratch"
    if target == "scratch":
        compile_source(source, asset_base=path.resolve().parent)
    elif target in ("html", "js"):
        from .targets import compile_web

        compile_web(source, path.resolve().parent, html=target == "html")
    elif target == "discord":
        from .targets import compile_discord

        compile_discord(source, path.resolve().parent)
    else:
        raise CompileError(f"unsupported .sc target '{target}'")
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="check.sh",
        description="Check ScratchCode .sc and .scb source files without creating build output.",
    )
    parser.add_argument(
        "--target",
        choices=_SC_TARGETS,
        help="target to check .sc files against (default: infer Scratch or Discord)",
    )
    parser.add_argument(
        "sources",
        nargs="*",
        type=Path,
        help="source files to check (default: find .sc and .scb files under the current directory)",
    )
    args = parser.parse_args(argv)
    sources = args.sources or _find_sources(Path.cwd())
    if not sources:
        print("check.sh: no .sc or .scb source files found", file=sys.stderr)
        return 1

    failures = 0
    for source in sources:
        try:
            target = check_source(source, args.target)
        except (CompileError, OSError, UnicodeError) as exc:
            print(f"FAIL {source}: {exc}", file=sys.stderr)
            failures += 1
        else:
            print(f"OK   {source} ({target})")

    checked = len(sources)
    if failures:
        print(f"Checked {checked} file(s): {failures} failed.")
        return 1
    print(f"Checked {checked} file(s): all passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
