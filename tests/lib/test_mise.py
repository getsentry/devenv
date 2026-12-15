from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from devenv import constants
from devenv.lib import mise


@pytest.fixture
def global_bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    monkeypatch.setattr(constants, "home", str(tmp_path / "home"))
    root = tmp_path / "home" / ".local" / "share" / "sentry-devenv"
    monkeypatch.setattr(constants, "root", str(root))
    return root / "bin"


def test_existing_installations(global_bin: Path, tmp_path: Path) -> None:
    on_path = tmp_path / "path" / "mise"
    user_install = tmp_path / "home" / ".local" / "bin" / "mise"
    devenv_install = global_bin / "mise"
    for binary in (on_path, user_install, devenv_install):
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o755)

    assert mise.ensure() == str(on_path)
    on_path.unlink()
    assert mise.ensure() == str(user_install)
    user_install.unlink()
    assert mise.ensure() == str(devenv_install)


def test_install_retries_and_reuses_binary(
    global_bin: Path, monkeypatch: pytest.MonkeyPatch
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

    installed = global_bin / "mise"
    with patch("urllib.request.urlretrieve", side_effect=download) as fetch:
        with pytest.raises(RuntimeError, match="code 23"):
            mise.ensure()
        assert not installed.exists()

        fail_install = False
        assert mise.ensure() == str(installed)
        assert mise.ensure() == str(installed)
        assert fetch.call_count == 2

    staged = Path(subprocess.check_output((installed,), text=True).strip())
    assert staged.is_relative_to(installed.parent)
    assert not staged.exists()


def test_download_failure(
    global_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(constants, "DARWIN", True)
    with (
        patch(
            "urllib.request.urlretrieve", side_effect=OSError("download failed")
        ),
        patch.object(mise.proc, "run") as run,
        pytest.raises(OSError, match="download failed"),
    ):
        mise.ensure()
    run.assert_not_called()
    assert not (global_bin / "mise").exists()


def test_unsupported_platform(
    global_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(constants, "DARWIN", False)
    monkeypatch.setattr(constants, "LINUX", False)
    with pytest.raises(SystemExit, match="Install mise"):
        mise.ensure()
