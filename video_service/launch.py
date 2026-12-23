"""Gate analysis until the parent has durably recorded this process group."""
import os
import sys


def main():
    if len(sys.argv) != 4 or sys.stdin.buffer.read(1) != b"1":
        return 2
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "analysis.py")
    os.execv(sys.executable, [sys.executable, script, *sys.argv[1:]])
    return 2


if __name__ == "__main__":
    sys.exit(main())
