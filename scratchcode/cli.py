import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from .compiler import CompileError, compile_file


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="scratchcode",
        description="Compile ScratchCode projects for Scratch, browser, Discord, or backend JavaScript.",
    )
    parser.add_argument("source", type=Path, help="ScratchCode source file (.sc or .scb)")
    parser.add_argument("-o", "--output", type=Path, help="output file (extension depends on target)")
    parser.add_argument(
        "--target",
        choices=("scratch", "html", "js", "discord", "backend"),
        default="scratch",
        help="compile target (default: scratch)",
    )
    args = parser.parse_args(argv)
    try:
        output = compile_file(args.source, args.output, target=args.target)
    except (CompileError, OSError) as exc:
        print(f"scratchcode: {exc}", file=sys.stderr)
        return 1
    print(f"Created {output}")
    if args.target == "discord":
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
