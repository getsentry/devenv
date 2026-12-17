from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import os
import urllib.request
from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch

import pytest

from devenv import constants
from devenv.lib import mise

PINNED = b"#!/bin/sh\necho pinned\n"
URL = (
    "https://github.com/jdx/mise/releases/download/"
    f"v{mise.version}/mise-v{mise.version}-linux-x64"
)


def write_mise(binary: Path, content: bytes) -> None:
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_bytes(content)
    binary.chmod(0o755)


@pytest.fixture
def global_bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    monkeypatch.setattr(constants, "home", str(tmp_path / "home"))
    root = tmp_path / "home" / ".local" / "share" / "sentry-devenv"
    monkeypatch.setattr(constants, "root", str(root))
    monkeypatch.setattr(constants, "LINUX", True)
    monkeypatch.setattr(constants, "SYSTEM_MACHINE", "linux_x86_64")
    monkeypatch.setattr(
        mise,
        "_assets",
        {"linux_x86_64": ("linux-x64", hashlib.sha256(PINNED).hexdigest())},
    )
    return root / "bin"


def instructions(global_bin: Path) -> Path:
    return global_bin.parent / "lib/mise/mise-self-update-instructions.toml"


@contextlib.contextmanager
def serve(content: bytes) -> Generator[None]:
    def urlopen(req: urllib.request.Request) -> io.BytesIO:
        assert req.full_url == URL
        return io.BytesIO(content)

    with patch("urllib.request.urlopen", side_effect=urlopen):
        yield


def test_existing_pinned_installations(
    global_bin: Path, tmp_path: Path
) -> None:
    on_path = tmp_path / "path" / "mise"
    user_install = tmp_path / "home" / ".local" / "bin" / "mise"
    devenv_install = global_bin / "mise"
    for binary in (on_path, user_install, devenv_install):
        write_mise(binary, PINNED)

    assert mise.ensure() == str(on_path)
    on_path.unlink()
    assert mise.ensure() == str(user_install)
    assert not instructions(global_bin).exists()
    user_install.unlink()
    assert mise.ensure() == str(devenv_install)
    assert "pins mise" in instructions(global_bin).read_text()


def test_installs_over_any_other_mise(global_bin: Path, tmp_path: Path) -> None:
    # Another version on PATH, and a devenv mise that `mise self-update` replaced.
    write_mise(tmp_path / "path" / "mise", b"other")
    write_mise(global_bin / "mise", b"self-updated")

    with serve(PINNED):
        assert mise.ensure() == str(global_bin / "mise")
    assert (global_bin / "mise").read_bytes() == PINNED
    assert os.access(global_bin / "mise", os.X_OK)
    assert os.listdir(global_bin) == ["mise"]
    assert f"pins mise {mise.version}" in instructions(global_bin).read_text()


def test_checksum_mismatch_installs_nothing(global_bin: Path) -> None:
    with serve(b"tampered"), pytest.raises(RuntimeError, match="checksum"):
        mise.ensure()
    assert os.listdir(global_bin) == []


def test_download_failure(global_bin: Path) -> None:
    with (
        patch("urllib.request.urlopen", side_effect=OSError("download failed")),
        pytest.raises(OSError, match="download failed"),
    ):
        mise.ensure()
    assert os.listdir(global_bin) == []


def test_unsupported_platform(
    global_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(constants, "SYSTEM_MACHINE", "freebsd_amd64")
    with pytest.raises(SystemExit, match="no pinned mise for freebsd_amd64"):
        mise.ensure()


def test_pins_match_the_compat_sync_example() -> None:
    path = Path(__file__).parents[2] / "examples/mise/devenv/sync.py"
    spec = importlib.util.spec_from_file_location("sync", path)
    assert spec is not None and spec.loader is not None
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)
    assert example.MISE_VERSION == mise.version
    pins = dict(mise._assets.values())
    for target, sha256 in example.MISE_SHA256.items():
        assert pins[target] == sha256
