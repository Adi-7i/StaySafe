"""Compatibility entry point using the secure interactive bootstrap workflow."""

import sys

from stayeasy.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["admin", "bootstrap", *sys.argv[1:]]))
