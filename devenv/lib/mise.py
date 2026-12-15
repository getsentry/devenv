from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import urllib.request

from devenv import constants
from devenv.lib import proc

_installer_url = (
    "https://github.com/jdx/mise/releases/latest/download/install.sh"
)

# The oldest mise that devenv sync is tested with. 2026.6.0 fails `mise
# install` in an untrusted repo, and 2025.6.0 hides an untrusted repo's tasks.
min_version = (2026, 12, 5)


def ensure() -> str:
    """Find mise, or install the latest release into devenv's global bin."""
    bindir = f"{constants.root}/bin"
    for path in (*os.get_exec_path(), f"{constants.home}/.local/bin", bindir):
        binary = shutil.which("mise", path=path or os.curdir)
        if binary:
            binary = os.path.abspath(binary)
            check_version(binary)
            return binary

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


def check_version(binary: str) -> None:
    """Exit with upgrade steps when binary is older than min_version."""
    out = subprocess.run(
        (binary, "--version"), stdout=subprocess.PIPE, text=True, check=True
    ).stdout
    version = (out.split() or [""])[0]
    try:
        found = tuple(int(part) for part in version.split("."))
    except ValueError:
        raise SystemExit(
            f"Cannot read the version of {binary} from `mise --version`: {out!r}"
        ) from None
    if found < min_version:
        wanted = ".".join(map(str, min_version))
        raise SystemExit(
            f"devenv needs mise {wanted} or newer, but {binary} is {version}. "
            "Upgrade it the way you installed it, such as `brew upgrade mise` "
            "or `mise self-update`."
        )
