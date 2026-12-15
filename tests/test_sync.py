from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from devenv import constants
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


# The tests below run the real mise with an empty HOME, so global and
# parent configs, trust, and task resolution behave as on a laptop.


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


@pytest.fixture
def repo(tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    assert shutil.which("mise"), "these tests need mise on PATH"
    root = tmp_path / "code" / "repo"
    subprocess.run(("git", "init", "--quiet", root), check=True)
    subdir = root / "subdir"
    subdir.mkdir()
    monkeypatch.chdir(subdir)
    use_environ(monkeypatch, {"PATH": "/usr/bin:/bin", "HOME": str(home)})
    return root


def use_environ(
    monkeypatch: pytest.MonkeyPatch, environ: dict[str, str]
) -> None:
    monkeypatch.setattr(constants, "user_environ", environ)
    monkeypatch.setattr(
        proc,
        "base_env",
        {"PATH": environ["PATH"], "HOME": environ["HOME"], "SHELL": "/bin/sh"},
    )


def run_sync(repo: Path) -> ExitCode:
    return main.devenv(("devenv", "sync"), str(repo.parent / "config.ini"))


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def setup_task(marker: Path, label: str) -> str:
    return f'[tasks.setup]\nrun = "echo {label} >> {marker}"\n'


def test_tools_only_repo(repo: Path) -> None:
    write(repo / "mise.toml", '[env]\n_.path = ["bin"]\n')
    assert run_sync(repo) == 0
    assert Path.cwd() == repo / "subdir"


def test_repo_setup_task_runs_once_per_sync(repo: Path) -> None:
    write(repo / "mise.toml", setup_task(repo / "setup.log", "repo"))
    assert run_sync(repo) == 0
    assert run_sync(repo) == 0
    assert (repo / "setup.log").read_text() == "repo\nrepo\n"

    write(repo / "mise.toml", '[tasks.setup]\nrun = "exit 19"\n')
    assert run_sync(repo) == 19


@pytest.mark.parametrize("where", ("global", "parent"))
def test_setup_task_outside_checkout_never_runs(
    repo: Path, home: Path, where: str
) -> None:
    marker = repo / "setup.log"
    config = {
        "global": home / ".config/mise/config.toml",
        "parent": repo.parent / "mise.toml",
    }[where]
    write(config, setup_task(marker, where))
    write(repo / "mise.toml", "[env]\nREPO = '1'\n")
    assert run_sync(repo) == 0
    assert not marker.exists()


@pytest.mark.parametrize("kind", ("toml", "file"))
def test_repo_setup_task_wins_over_global(
    repo: Path, home: Path, kind: str
) -> None:
    marker = repo / "setup.log"
    write(home / ".config/mise/config.toml", setup_task(marker, "global"))
    if kind == "toml":
        write(repo / "mise.toml", setup_task(marker, "repo"))
    else:
        write(repo / "mise.toml", "")
        write(
            repo / "mise-tasks/setup",
            f"#!/bin/sh\necho repo >> {marker}\n",
            0o755,
        )
    assert run_sync(repo) == 0
    assert marker.read_text() == "repo\n"


def test_task_discovery_failure_exits_with_diagnostics(
    repo: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    write(repo / "mise.toml", "")
    write(
        repo / "mise-tasks/setup", "#!/bin/sh\n#MISE depends=[\ntrue\n", 0o755
    )
    with pytest.raises(
        SystemExit, match="cannot tell whether .* defines a setup task"
    ):
        run_sync(repo)
    assert "failed to parse task header" in capfd.readouterr().err


def test_destination_repo_tools_win_over_active_checkout(
    repo: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A shell with mise activated in another checkout runs devenv fetch.
    other = repo.parent / "other"
    for root, label in ((other, "other"), (repo, "repo")):
        write(root / "mise.toml", '[env]\n_.path = ["bin"]\n')
        write(root / "bin/tool", f"#!/bin/sh\necho {label}\n", 0o755)
    write(
        repo / "mise.toml",
        '[env]\n_.path = ["bin"]\n[tasks.setup]\nrun = "tool > setup.log"\n',
    )
    mise = shutil.which("mise")
    assert mise is not None
    isolated = {
        "PATH": f"{os.path.dirname(mise)}:/usr/bin:/bin",
        "HOME": str(home),
    }
    subprocess.run(
        ("mise", "trust", "--quiet"), cwd=other, env=isolated, check=True
    )
    activated = subprocess.run(
        (
            "bash",
            "-c",
            'eval "$(mise activate bash)"; eval "$(mise hook-env -s bash)"; env -0',
        ),
        cwd=other,
        env=isolated,
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    ).stdout
    environ = dict(line.split("=", 1) for line in activated.split("\0") if line)
    assert environ["PATH"].startswith(str(other / "bin"))
    use_environ(monkeypatch, environ)
    assert run_sync(repo) == 0
    assert (repo / "setup.log").read_text() == "repo\n"


def test_sync_hook_replaces_setup_task(repo: Path) -> None:
    write(repo / "mise.toml", setup_task(repo / "setup.log", "repo"))
    write(repo / ".devenv/sync.py", "def main(context): return 0\n")
    assert run_sync(repo) == 0
    assert not (repo / "setup.log").exists()


@pytest.mark.parametrize("other_mise_on_path", (False, True))
def test_sync_hook_uses_mise_environment(
    repo: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    other_mise_on_path: bool,
) -> None:
    write(
        repo / "mise.toml",
        '[env]\n_.path = ["tools"]\nMISE_TEST_ENV = "active"\n',
    )
    write(
        repo.parent / "config.ini",
        f"[devenv]\ncoderoot = {repo.parent / 'coderoot'}\n",
    )
    write(repo / "tools/test-tool", '#!/bin/sh\necho "$MISE_TEST_ENV"\n', 0o755)
    path = "/usr/bin:/bin"
    if other_mise_on_path:
        write(repo / "fake/mise", "#!/bin/sh\nexit 1\n", 0o755)
        path = f"{repo / 'fake'}:{path}"
    use_environ(monkeypatch, {"PATH": path, "HOME": str(home)})
    write(
        repo / ".devenv/sync.py",
        """
import os
from pathlib import Path

from devenv.lib import proc

def main(context):
    root = Path.cwd()
    assert context == {
        "reporoot": str(root), "repo": root.name, "coderoot": str(root.parent / "coderoot")
    }
    assert os.environ["MISE_TEST_ENV"] == "active"
    assert proc.base_env["PATH"] == os.environ["PATH"]
    assert proc.run(("mise", "--version"), stdout=True)
    assert proc.run(("test-tool",), stdout=True) == "active"
    return 42
""",
    )
    assert run_sync(repo) == 42
    assert Path.cwd() == repo / "subdir"


def test_failed_install_stops_before_hook(repo: Path) -> None:
    write(repo / "mise.toml", "[tools\n")
    write(repo / ".devenv/sync.py", "raise AssertionError('hook ran')\n")
    assert run_sync(repo) == 1


def no_mise() -> str:
    raise AssertionError("devenv sync ran mise")


def test_minimum_version_checked_before_mise(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("devenv.lib.mise.ensure", no_mise)
    write(repo / "mise.toml", "")
    write(repo / ".devenv/config.ini", "[devenv]\nminimum_version = 999.0.0\n")
    with pytest.raises(SystemExit, match="minimum version"):
        run_sync(repo)


def test_only_root_mise_toml_enables_mise(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("devenv.lib.mise.ensure", no_mise)
    for config in (
        "../mise.toml",
        "subdir/mise.toml",
        ".mise.toml",
        ".tool-versions",
    ):
        write(repo / config, "")
    assert run_sync(repo) == 1

    write(repo / ".devenv/sync.py", "def main(context): return 12\n")
    assert run_sync(repo) == 12
