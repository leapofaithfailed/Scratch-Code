import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from .compiler import CompileError, compile_file
from .scj import is_minecraft_plugin_source


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="scratchcode",
        description="Compile ScratchCode projects for Scratch, web, Discord, backend JavaScript, Java, or Minecraft.",
    )
    parser.add_argument(
        "source",
        type=Path,
        help="ScratchCode source file (.sc, .scb, or .scj) or an SCJ project folder",
    )
    parser.add_argument("-o", "--output", type=Path, help="output file (extension depends on target)")
    parser.add_argument(
        "--target",
        choices=("scratch", "html", "js", "discord", "backend", "java", "jar", "minecraft"),
        help="default: scratch for .sc, backend for .scb, java for regular .scj, minecraft for plugin .scj, jar for an SCJ project folder",
    )
    parser.add_argument(
        "--minecraft-api",
        action="append",
        type=Path,
        metavar="PATH",
        help="Bukkit-compatible API JAR or classes directory for --target minecraft; repeat for dependencies",
    )
    args = parser.parse_args(argv)
    default_targets = {".sc": "scratch", ".scb": "backend", ".scj": "java"}
    try:
        target = args.target
        if target is None:
            if args.source.is_dir():
                target = "jar"
            else:
                target = default_targets.get(args.source.suffix.lower(), "scratch")
                if (
                    args.source.suffix.lower() == ".scj"
                    and is_minecraft_plugin_source(args.source.read_text(encoding="utf-8"))
                ):
                    target = "minecraft"
        compile_options = {"target": target}
        if args.minecraft_api:
            compile_options["minecraft_api"] = args.minecraft_api
        output = compile_file(args.source, args.output, **compile_options)
    except (CompileError, OSError, UnicodeError) as exc:
        print(f"scratchcode: {exc}", file=sys.stderr)
        return 1
    print(f"Created {output}")
    if target == "discord":
        answer = _ask_run_bot()
        if answer is None:
            return 0
        node = shutil.which("node")
        if not node:
            print("scratchcode: Node.js is required to run the Discord bot", file=sys.stderr)
            return 1
        try:
            return subprocess.run([node, str(output)], check=False).returncode
        except OSError as exc:
            print(f"scratchcode: could not start the Discord bot: {exc}", file=sys.stderr)
            return 1
    return 0


def _ask_run_bot():
    while True:
        try:
            answer = input("Run the Discord bot now? [y/N]: ").strip().lower()
        except EOFError:
            return None
        if answer in ("y", "yes"):
            return True
        if answer in ("", "n", "no"):
            return None
        print("Please answer yes or no.")
