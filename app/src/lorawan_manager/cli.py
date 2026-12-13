import argparse
from pathlib import Path
import subprocess
import sys


def build_command():
    return [sys.executable, "-m", "platformio", "run",
            "--project-dir", "firmware", "--environment", "drain_bench"]


def main():
    parser = argparse.ArgumentParser(description="Build the drain sensor bench firmware.")
    parser.add_argument("command", choices=["build"])
    parser.add_argument("--project", type=Path, default=Path.cwd())
    args = parser.parse_args()
    return subprocess.call(build_command(), cwd=args.project)
