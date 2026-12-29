"""Run both test suites offline from any working directory with Python 3.11+."""

from pathlib import Path
import subprocess
import sys


def main():
    root = Path(__file__).resolve().parent
    for extra in ([], ["-s", "inventory"]):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-m", "unittest", "discover", *extra],
            cwd=root,
        )
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
