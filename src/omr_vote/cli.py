"""omr-vote COMMAND [ARGS]: one entry for the modules of this package.

Every command is a module with its own arguments; its docstring is its manual
(`omr-vote COMMAND` without arguments prints the usage).
"""
import runpy
import sys

from . import __version__

# command: (module, what it does)
COMMANDS = {
    "norm": ("norm", "MusicXML of an OMR engine -> one voice as a list of measures"),
    "merge": ("merge", "align the readings of one voice bar by bar and vote"),
    "movement": ("merge_mvt", "vote every voice of a directory of readings"),
    "apply": ("apply_overrides", "copy the voted voices and apply the overrides file"),
    "apply-staff": ("piano_apply", "apply overrides to a multi-layer staff reading"),
    "review-map": ("review_map", "map the vote's review list onto the overridden bars"),
    "compare": ("compare", "compare a further edition with the voted result"),
}


def usage():
    w = max(map(len, COMMANDS))
    lines = ["usage: omr-vote COMMAND [ARGS]", "", "commands:"]
    lines += [f"  {c:<{w}}  {h}" for c, (_m, h) in COMMANDS.items()]
    return "\n".join(lines)


def run(command, args):
    """Run the command's module as the main module, as `python -m` does, with
    sys.argv[0] = the command."""
    sys.argv = ["omr-vote " + command] + list(args)
    runpy._run_module_as_main(__package__ + "." + COMMANDS[command][0], alter_argv=False)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(usage())
        return 0 if argv else 2
    if argv[0] == "--version":
        print("omr-vote", __version__)
        return 0
    if argv[0] not in COMMANDS:
        print(f"omr-vote: no command {argv[0]!r}\n\n{usage()}", file=sys.stderr)
        return 2
    if argv[1:] in (["-h"], ["--help"]):
        mod = __import__(__package__ + "." + COMMANDS[argv[0]][0], fromlist=["__doc__"])
        print(mod.__doc__.strip())
        return 0
    run(argv[0], argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
