"""Starts Sona Share."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from sona_share.app import main  # noqa: E402

main()
