from __future__ import annotations

import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from devenv import constants
from devenv.lib import mise


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    monkeypatch.setattr(constants, "home", str(tmp_path / "home"))
    repo = tmp_path / "repo"
    repo.mkdir()
    return repo


def test_existing_installations(repo: Path, tmp_path: Path) -> None:
    on_path = tmp_path / "path" / "mise"
    user_install = tmp_path / "home" / ".local" / "bin" / "mise"
    for binary in (on_path, user_install):
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o755)

    assert mise.ensure(str(repo)) == str(on_path)
    on_path.unlink()
    assert mise.ensure(str(repo)) == str(user_install)
    assert not (repo / ".devenv").exists()


def test_fetch_ignores_source_checkout_mise(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source" / ".devenv" / "bin"
    shared = tmp_path / "tools"
    target = repo / ".devenv" / "bin"
    for directory in (source, shared, target):
        directory.mkdir(parents=True)
        (directory / "mise").touch(mode=0o755)

    monkeypatch.setenv("PATH", os.pathsep.join((str(source), str(shared))))
    assert mise.ensure(str(repo)) == str(shared / "mise")
    monkeypatch.setenv("PATH", str(source))
    assert mise.ensure(str(repo)) == str(target / "mise")


def test_install_retries_and_reuses_binary(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(constants, "LINUX", True)
    fail_install = True

    def download(url: str, dest: str) -> None:
        assert (
            url
            == "https://github.com/jdx/mise/releases/latest/download/install.sh"
        )
        Path(dest).write_text(f"""set -eu
cat > "$MISE_INSTALL_PATH" <<EOF
#!/bin/sh
echo "$MISE_INSTALL_PATH"
EOF
chmod +x "$MISE_INSTALL_PATH"
exit {23 if fail_install else 0}
""")

    installed = repo / ".devenv" / "bin" / "mise"
    with patch("urllib.request.urlretrieve", side_effect=download) as fetch:
        with pytest.raises(RuntimeError, match="code 23"):
            mise.ensure(str(repo))
        assert not installed.exists()

        fail_install = False
        assert mise.ensure(str(repo)) == str(installed)
        assert mise.ensure(str(repo)) == str(installed)
        assert fetch.call_count == 2

    staged = Path(subprocess.check_output((installed,), text=True).strip())
    assert staged.is_relative_to(installed.parent)
    assert not staged.exists()


def test_download_failure(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(constants, "DARWIN", True)
    with (
        patch(
            "urllib.request.urlretrieve", side_effect=OSError("download failed")
        ),
        patch.object(mise.proc, "run") as run,
        pytest.raises(OSError, match="download failed"),
    ):
        mise.ensure(str(repo))
    run.assert_not_called()
    assert not (repo / ".devenv" / "bin" / "mise").exists()


def test_unsupported_platform(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(constants, "DARWIN", False)
    monkeypatch.setattr(constants, "LINUX", False)
    with pytest.raises(SystemExit, match="Install mise"):
        mise.ensure(str(repo))
