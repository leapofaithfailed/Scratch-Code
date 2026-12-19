import argparse
import os
import sys
import tempfile
from pathlib import Path

from .compiler import CompileError, _parse_source, compile_source
from .scj import (
    build_jar,
    compile_minecraft_scj,
    compile_scj,
    is_minecraft_plugin_source,
)


_EXCLUDED_DIRECTORIES = {".git", ".venv", "__pycache__", "build", "node_modules", "venv"}
_SC_TARGETS = ("scratch", "html", "js", "discord", "backend", "java", "jar", "minecraft")


def _find_sources(root):
    sources = []
    for current, directories, filenames in os.walk(root):
        directories[:] = sorted(
            name for name in directories if name not in _EXCLUDED_DIRECTORIES
        )
        sources.extend(
            Path(current) / name
            for name in filenames
            if Path(name).suffix.lower() in (".sc", ".scb", ".scj")
        )
    return sorted(sources)


def check_source(path, target=None):
    path = Path(path)
    source = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix == ".scb":
        if target not in (None, "backend"):
            raise CompileError(".scb files only support the backend target")
        from .backend import compile_backend

        compile_backend(source)
        return "backend"
    if suffix == ".scj":
        if target is None and is_minecraft_plugin_source(source):
            compile_minecraft_scj(source)
            return "minecraft"
        if target not in (None, "java", "jar", "minecraft"):
            raise CompileError(".scj files only support the java, jar, and minecraft targets")
        if target == "minecraft":
            compile_minecraft_scj(source)
            return "minecraft"
        class_name, java_source = compile_scj(source)
        if target == "jar":
            with tempfile.TemporaryDirectory(prefix="scratchcode-check-") as directory:
                build_jar(java_source, class_name, Path(directory) / f"{class_name}.jar")
            return "jar"
        return "java"
    if suffix != ".sc":
        raise CompileError("syntax checking supports .sc, .scb, and .scj files")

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
        description="Check ScratchCode .sc, .scb, and .scj source files without creating build output.",
    )
    parser.add_argument(
        "--target",
        choices=_SC_TARGETS,
        help="target to check source files against (default: infer from source syntax)",
    )
    parser.add_argument(
        "sources",
        nargs="*",
        type=Path,
        help="source files to check (default: find .sc, .scb, and .scj files under the current directory)",
    )
    args = parser.parse_args(argv)
    sources = args.sources or _find_sources(Path.cwd())
    if not sources:
        print("check.sh: no .sc, .scb, or .scj source files found", file=sys.stderr)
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
