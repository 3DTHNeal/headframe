"""Entry point for `python -m headframe` (run from tools/) and the `headframe` command that `pip install -e .` adds."""
import sys
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parents[2]


def run() -> None:
    # The example workspace is read from the clone, so a copy in site-packages can't work.
    if not (CODE_ROOT / "example").is_dir():
        sys.exit("Headframe runs from a clone of its repository. Install it with `pip install -e .` from the clone, "
                 "not `pip install .`.")
    from headframe.cli import main

    sys.exit(main())


if __name__ == "__main__":
    run()
