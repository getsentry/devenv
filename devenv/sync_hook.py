"""Run a repo's sync.py under `mise exec`, for repos that move to mise in steps.

`devenv sync` starts this module in a repo that has both `mise.toml` and
`sync.py`. Delete it when devenv drops `sync.py` support.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Sequence

from devenv import sync
from devenv.lib import proc
from devenv.lib.repository import Repository


def main(argv: Sequence[str] | None = None) -> int:
    """Run sync.py of the repo in the current directory."""
    parser = argparse.ArgumentParser(prog="python -m devenv.sync_hook")
    parser.add_argument("--coderoot", required=True)
    args = parser.parse_args(argv)
    # mise exec put the repo's tools first on PATH. Keep them ahead of
    # devenv's global bins in the commands that sync.py runs.
    proc.use_base_path(os.environ["PATH"])
    return sync.run_hook(Repository(os.getcwd()), args.coderoot)


if __name__ == "__main__":
    raise SystemExit(main())
