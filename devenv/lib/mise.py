from __future__ import annotations

import os
import shutil
import tempfile
import urllib.request

from devenv import constants
from devenv.lib import proc

_installer_url = (
    "https://github.com/jdx/mise/releases/latest/download/install.sh"
)


def ensure() -> str:
    """Find mise, or install the latest release into devenv's global bin."""
    bindir = f"{constants.root}/bin"
    for path in (*os.get_exec_path(), f"{constants.home}/.local/bin", bindir):
        binary = shutil.which("mise", path=path or os.curdir)
        if binary:
            return os.path.abspath(binary)

    if not (constants.DARWIN or constants.LINUX):
        raise SystemExit(
            f"Install mise for {constants.SYSTEM_MACHINE}: "
            "https://mise.jdx.dev/installing-mise.html"
        )
    os.makedirs(bindir, exist_ok=True)
    binary = f"{bindir}/mise"
    print(f"Installing the latest mise into {bindir}...")
    with tempfile.TemporaryDirectory(dir=bindir) as tmpd:
        installer = f"{tmpd}/install.sh"
        urllib.request.urlretrieve(_installer_url, installer)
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
