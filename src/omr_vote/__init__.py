"""omr-vote: bar-by-bar alignment and voting of several OMR readings of the same
music, and the override files that record what was corrected by hand."""
import os
import sys

__version__ = "0.1.0"
PKG = os.path.dirname(os.path.abspath(__file__))


def command(name):
    """The argument list that starts another omr-vote command in a new process, also
    under `python -I` and without the package being installed."""
    return [sys.executable, "-I", os.path.join(PKG, "launch.py"), name]
