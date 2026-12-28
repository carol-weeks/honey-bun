"""Starts Honey Bun."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from honey_bun.app import main  # noqa: E402

main()
