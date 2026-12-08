#!/usr/bin/env python3
"""Start the omr-vote command line from this file's path, without installing the
package and under `python -I` (which ignores PYTHONPATH and the script's directory):

    python -I src/omr_vote/launch.py COMMAND [ARGS]

bin/omr-vote does the same."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from omr_vote.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
