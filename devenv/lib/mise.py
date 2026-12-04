from __future__ import annotations

import os
import shutil
import tempfile
import urllib.request

from devenv import constants
from devenv.lib import fs
from devenv.lib import proc


def ensure(reporoot: str) -> str:
    """Find mise, or install it in this checkout's .devenv/bin."""
    repo_bin = f"{reporoot}/.devenv/bin"
    for path in (*os.get_exec_path(), f"{constants.home}/.local/bin", repo_bin):
        binary = shutil.which("mise", path=path or os.curdir)
        if binary:
            # A fetch started inside another checkout inherits its direnv PATH.
            bindir = os.path.realpath(path)
            if bindir.endswith("/.devenv/bin") and bindir != os.path.realpath(
                repo_bin
            ):
                continue
            return os.path.abspath(binary)

    if not (constants.DARWIN or constants.LINUX):
        raise SystemExit(
            f"Install mise for {constants.SYSTEM_MACHINE} and run devenv sync again: "
            "https://mise.jdx.dev/installing-mise.html"
        )
    binroot = fs.ensure_binroot(os.path.abspath(reporoot))
    binary = f"{binroot}/mise"
    print(f"Installing mise into {binroot}...")
    with tempfile.TemporaryDirectory(dir=binroot) as tmpd:
        installer = f"{tmpd}/install.sh"
        urllib.request.urlretrieve(
            "https://github.com/jdx/mise/releases/latest/download/install.sh",
            installer,
        )
        staged = f"{tmpd}/mise"
        proc.run(
            ("/bin/sh", installer),
            env={
                "MISE_INSTALL_PATH": staged,
                "MISE_INSTALL_HELP": "0",
                "TMPDIR": tmpd,
            },
        )
        os.replace(staged, binary)
    return binary
