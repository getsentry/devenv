from __future__ import annotations

import hashlib
import os
import shutil
import tempfile

from devenv import constants
from devenv.lib import archive

# The one mise that devenv runs. To bump it, update version and the sha256 of
# each raw binary from the release's SHASUMS256.txt, here and in
# examples/mise/devenv/sync.py.
version = "2026.12.8"

_assets = {
    "darwin_arm64": (
        "macos-arm64",
        "1941b8ff0f17bbe138f724200fedfa9e58e4d91557f168c8e2f32060ff2fc66d",
    ),
    "darwin_x86_64": (
        "macos-x64",
        "9df7cbba3e5ff56192997bcd6427f8e79fef4bcdda03d2ef61898dc36980dd73",
    ),
    "linux_aarch64": (
        "linux-arm64",
        "75b611916d658173af128abce62c8b9ed1614e1e902d65b036098db0366f6b8b",
    ),
    "linux_x86_64": (
        "linux-x64",
        "c2857f0ac537563ddd883127d8f7f8278d9cce7bf3705559eb4bf19ff7116b1d",
    ),
}


def ensure() -> str:
    """Find the pinned mise by sha256, or install it into devenv's global bin.

    Any other mise, such as another version or one that `mise self-update`
    replaced, is skipped, and devenv installs and runs its own.
    """
    asset = _assets.get(constants.SYSTEM_MACHINE)
    if asset is None or not (constants.DARWIN or constants.LINUX):
        raise SystemExit(
            f"devenv has no pinned mise for {constants.SYSTEM_MACHINE}."
        )
    target, sha256 = asset
    bindir = f"{constants.root}/bin"
    for path in (*os.get_exec_path(), f"{constants.home}/.local/bin", bindir):
        binary = shutil.which("mise", path=path or os.curdir)
        if binary and _sha256(binary) == sha256:
            binary = os.path.abspath(binary)
            break
    else:
        binary = _install(bindir, target, sha256)
    if binary == f"{bindir}/mise":
        _disable_self_update()
    return binary


def _install(bindir: str, target: str, sha256: str) -> str:
    os.makedirs(bindir, exist_ok=True)
    print(f"Installing mise {version} into {bindir}...")
    url = (
        f"https://github.com/jdx/mise/releases/download/v{version}/"
        f"mise-v{version}-{target}"
    )
    with tempfile.TemporaryDirectory(dir=bindir) as tmpd:
        staged = archive.download(url, sha256, dest=f"{tmpd}/mise")
        os.chmod(staged, 0o755)
        os.replace(staged, f"{bindir}/mise")
    return f"{bindir}/mise"


def _sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _disable_self_update() -> None:
    # mise refuses `mise self-update` and self_update.auto when this file is
    # under its install prefix, two levels above the binary
    # (https://mise.jdx.dev/packaging.html).
    lib = f"{constants.root}/lib/mise"
    os.makedirs(lib, exist_ok=True)
    with open(f"{lib}/mise-self-update-instructions.toml", "w") as f:
        f.write(
            f'message = "devenv pins mise {version} by sha256. To change it, '
            'update devenv/lib/mise.py in getsentry/devenv."\n'
        )
