from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest

EXAMPLE = Path(__file__).parent.parent / "examples/mise/devenv"


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    subprocess.run(("git", "init", "--quiet", root), check=True)
    shutil.copytree(EXAMPLE, root / "devenv")
    for name in os.environ:
        if name.startswith("MISE_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return root


def write_setup(repo: Path, run: str) -> None:
    (repo / "mise.toml").write_text(f'[tasks.setup]\nrun = "{run}"\n')


def real_mise() -> str:
    mise = shutil.which("mise")
    assert mise is not None, "these tests need mise on PATH"
    return os.path.abspath(mise)


def sync(repo: Path) -> int:
    # Load and call sync.py as devenv 1.40.0 does.
    spec = importlib.util.spec_from_file_location(
        "sync", repo / "devenv/sync.py"
    )
    assert spec is not None and spec.loader is not None
    module = ModuleType(spec.name)
    spec.loader.exec_module(module)
    context = {
        "reporoot": str(repo),
        "repo": repo.name,
        "coderoot": str(repo.parent),
    }
    rc = module.main(context)
    assert isinstance(rc, int)
    return rc


def test_runs_setup_with_mise_on_path(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", f"{os.path.dirname(real_mise())}:/usr/bin:/bin")
    write_setup(repo, f"echo ran >> {repo / 'setup.log'}")
    assert sync(repo) == 0
    assert (repo / "setup.log").read_text() == "ran\n"

    write_setup(repo, "exit 19")
    assert sync(repo) == 19


def test_installs_mise_into_devenv_bin(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mise = real_mise()
    # A mise of another version on PATH is skipped.
    other = tmp_path / "other"
    other.mkdir()
    (other / "mise").write_text("#!/bin/sh\nexit 99\n")
    (other / "mise").chmod(0o755)
    monkeypatch.setenv("PATH", f"{other}:/usr/bin:/bin")

    def download(url: str, dest: str) -> None:
        assert url.startswith(
            "https://github.com/jdx/mise/releases/download/v2026.12.8/mise-v2026.12.8-"
        )
        shutil.copy(mise, dest)

    write_setup(repo, f"echo ran >> {repo / 'setup.log'}")
    with patch("urllib.request.urlretrieve", side_effect=download):
        assert sync(repo) == 0
    root = tmp_path / "home/.local/share/sentry-devenv"
    assert sorted(os.listdir(root / "bin")) == ["mise"]
    instructions = root / "lib/mise/mise-self-update-instructions.toml"
    assert "pins mise 2026.12.8" in instructions.read_text()
    assert (repo / "setup.log").read_text() == "ran\n"


def test_checksum_mismatch_exits(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "/usr/bin:/bin")

    def download(url: str, dest: str) -> None:
        Path(dest).write_text("tampered\n")

    write_setup(repo, "true")
    with (
        patch("urllib.request.urlretrieve", side_effect=download),
        pytest.raises(SystemExit, match="mise checksum mismatch"),
    ):
        sync(repo)
    bindir = tmp_path / "home/.local/share/sentry-devenv/bin"
    assert os.listdir(bindir) == []
