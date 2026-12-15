from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from devenv import main
from devenv.lib import proc
from devenv.lib.modules import ExitCode


def test(tmp_path: str) -> None:
    config_path = f"{tmp_path}/.config/sentry-devenv/config.ini"
    coderoot = f"{tmp_path}/code"
    reporoot = f"{coderoot}/repo"

    subprocess.run(("git", "init", reporoot))

    os.makedirs(f"{reporoot}/devenv")
    with open(f"{reporoot}/devenv/config.ini", "w") as f:
        pass
    with open(f"{reporoot}/devenv/sync.py", "w") as f:
        f.write("""
import devenv

def main(context: dict[str, str]) -> int:
    return 123
""")

    # devenv sync should be able to be run from places other than reporoot...
    os.chdir(f"{reporoot}/devenv")

    rc = main.devenv(("/path/to/argv0", "sync"), config_path)
    assert rc == 123

    # ...and leave the cwd unchanged
    assert os.getcwd() == f"{reporoot}/devenv"


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    subprocess.run(("git", "init", "--quiet", root), check=True)
    subdir = root / "subdir"
    subdir.mkdir()
    monkeypatch.chdir(subdir)

    mise = tmp_path / "mise"
    mise.write_text("""#!/bin/sh
case "$1" in
    install)
        : > installed
        if [ -f fail-install ]; then exit 17; fi
        ;;
    exec)
        [ "$2" = "--" ] || exit 1
        shift 2
        export PATH="$PWD/tools:$PATH" HOME="$PWD/home" MISE_TEST_ENV=active
        exec "$@"
        ;;
    tasks)
        [ "$2 $3" = "info setup" ] && [ -f has-setup ] || exit 1
        ;;
    run)
        [ "$2" = setup ] || exit 1
        : > ran-setup
        if [ -f fail-setup ]; then exit 19; fi
        ;;
    --version) echo "test mise" ;;
    *) exit 1 ;;
esac
""")
    mise.chmod(0o755)
    monkeypatch.setattr("devenv.lib.mise.ensure", lambda: str(mise))
    return root


def run_sync(repo: Path) -> ExitCode:
    return main.devenv(("devenv", "sync"), str(repo.parent / "config.ini"))


@pytest.mark.parametrize(
    "config",
    (
        "mise.toml",
        ".mise.toml",
        "mise/config.toml",
        ".mise/config.toml",
        ".config/mise.toml",
        ".config/mise/config.toml",
        ".config/mise/mise.toml",
    ),
)
def test_mise_only(repo: Path, config: str) -> None:
    path = repo / config
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    assert run_sync(repo) == 0
    assert (repo / "installed").is_file()
    assert Path.cwd() == repo / "subdir"


def test_mise_setup_task_runs_after_install(repo: Path) -> None:
    (repo / "mise.toml").touch()
    (repo / "has-setup").touch()
    assert run_sync(repo) == 0
    assert (repo / "installed").is_file()
    assert (repo / "ran-setup").is_file()

    (repo / "fail-setup").touch()
    assert run_sync(repo) == 19


def test_sync_hook_replaces_setup_task(repo: Path) -> None:
    (repo / "mise.toml").touch()
    (repo / "has-setup").touch()
    (repo / ".devenv").mkdir()
    (repo / ".devenv/sync.py").write_text("def main(context): return 0")
    assert run_sync(repo) == 0
    assert not (repo / "ran-setup").exists()


@pytest.mark.parametrize("other_mise_on_path", (False, True))
def test_sync_hook_uses_mise_environment(
    repo: Path, monkeypatch: pytest.MonkeyPatch, other_mise_on_path: bool
) -> None:
    (repo / ".mise.toml").touch()
    (repo.parent / "config.ini").write_text(
        f"[devenv]\ncoderoot = {repo.parent / 'coderoot'}\n"
    )
    (repo / "tools").mkdir()
    # A fetch may start from a clean PATH or from another active checkout.
    git = shutil.which("git")
    assert git is not None
    (repo / "subdir/git").symlink_to(git)
    if other_mise_on_path:
        (repo / "subdir/mise").symlink_to("/usr/bin/false")
    monkeypatch.setitem(proc.base_env, "PATH", str(repo / "subdir"))
    test_tool = repo / "tools" / "test-tool"
    test_tool.write_text('#!/bin/sh\necho "$MISE_TEST_ENV"\n')
    test_tool.chmod(0o755)
    global_bin = repo / "home/.local/share/sentry-devenv/bin"
    global_bin.mkdir(parents=True)
    (global_bin / "test-tool").symlink_to("/usr/bin/false")

    (repo / ".devenv").mkdir()
    (repo / ".devenv/sync.py").write_text("""
from pathlib import Path
import os

from devenv.lib import proc

def main(context):
    root = Path.cwd()
    assert (root / "installed").is_file()
    assert context == {
        "reporoot": str(root), "repo": root.name, "coderoot": str(root.parent / "coderoot")
    }
    assert os.environ["MISE_TEST_ENV"] == "active"
    assert proc.run(("mise", "--version"), stdout=True) == "test mise"
    assert proc.run(("test-tool",), stdout=True) == "active"
    return 42
""")

    assert run_sync(repo) == 42
    assert Path.cwd() == repo / "subdir"


def test_failed_install_stops_before_hook(repo: Path) -> None:
    (repo / "mise.toml").touch()
    (repo / "fail-install").touch()
    (repo / ".devenv").mkdir()
    (repo / ".devenv/sync.py").write_text("raise AssertionError('hook ran')")
    assert run_sync(repo) == 17


def test_minimum_version_checked_before_mise_install(repo: Path) -> None:
    (repo / "mise.toml").touch()
    (repo / ".devenv").mkdir()
    (repo / ".devenv/config.ini").write_text(
        "[devenv]\nminimum_version = 999.0.0\n"
    )
    with pytest.raises(SystemExit, match="minimum version"):
        run_sync(repo)
    assert not (repo / "installed").exists()


def test_only_repo_mise_config_enables_mise(repo: Path) -> None:
    (repo.parent / "mise.toml").touch()
    (repo / "subdir/mise.toml").touch()
    (repo / ".tool-versions").touch()
    (repo / ".python-version").touch()
    assert run_sync(repo) == 1

    (repo / ".devenv").mkdir()
    (repo / ".devenv/sync.py").write_text("def main(context): return 12")
    assert run_sync(repo) == 12
    assert not (repo / "installed").exists()
