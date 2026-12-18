from __future__ import annotations

import io
import os
import re
import shutil
import signal
import subprocess
import tarfile
from pathlib import Path

import pytest

SETUP_SH = Path(__file__).resolve().parents[1] / "setup.sh"
SCRIPT = SETUP_SH.read_text()
SYSTEM_PATH = "\tPATH=/usr/bin:/bin:/usr/sbin:/sbin\n"
SHELL = shutil.which("dash") or "/bin/sh"
TAR = shutil.which("tar") or "/usr/bin/tar"


def script_constant(name: str) -> str:
    return SCRIPT.split(f"\n{name}=", 1)[1].split("\n", 1)[0]


MISE_SHA256 = script_constant("MISE_SHA256")
SETUP_REF = script_constant("SETUP_REF")
NOT_A_SHA = "is not a commit SHA"
MISE_URL = "https://github.com/jdx/mise/releases/download/v2026.12.8/mise-v2026.12.8-macos-arm64"
GH_CHECKSUM = (
    "sha256:629e8b6ea3d0e915091e65ef6477515c839885eba7c188383dc8773702c746d1"
)
LOGIN = "auth login --hostname github.com --git-protocol ssh --web --skip-ssh-key --scopes write:public_key"


def write_executable(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


class Machine:
    """A HOME and stub commands standing in for a fresh macOS laptop.

    setup.sh uses only the system PATH, so the machine runs a copy of it
    that puts the stubs ahead of the system directories. Each stub exits
    non-zero when FAIL names it.
    """

    def __init__(self, tmp: Path) -> None:
        self.home = tmp / "home"
        self.stubs = tmp / "stubs"
        self.log = tmp / "log"
        for d in (self.home, self.stubs, self.log):
            d.mkdir()
        assert SCRIPT.count(SYSTEM_PATH) == 1
        self.script = SCRIPT.replace(
            SYSTEM_PATH, SYSTEM_PATH.replace("PATH=", f"PATH={self.stubs}:")
        )
        self.setup_sh = tmp / "setup.sh"
        self.setup_sh.write_text(self.script)
        self.platform("Darwin", "arm64", "26.2")
        self.release = tmp / "release"
        self.mise_release("2026.12.8")
        self.setup_tarball = tmp / "setup.tar.gz"
        self.write_setup_tarball()
        write_executable(
            self.stubs / "curl",
            f"""\
[ "${{FAIL:-}}" = curl ] && exit 22
while [ "$1" != -o ]; do shift; done
cp {self.release} "$2"
echo "$3" >> {self.log}/curl
case "${{FAIL:-}}" in curl-INT | curl-TERM) kill -s "${{FAIL#curl-}}" "$PPID" ;; esac""",
        )
        write_executable(
            self.stubs / "sha256sum",
            f"""\
case "${{FAIL:-}}" in
sha256sum) exit 1 ;;
sha256sum-mismatch) echo "{"0" * 64}  $1" ;;
*) if cmp -s "$1" {self.release}; then echo "{MISE_SHA256}  $1"; else echo "{"1" * 64}  $1"; fi ;;
esac""",
        )
        write_executable(
            self.stubs / "gh",
            f"""\
echo "$*" >> {self.log}/gh
case "$1 $2" in
"auth status") [ -n "${{GH_TOKEN:-}}" ] || [ -f {self.log}/authed ]; exit ;;
"auth login") [ "${{FAIL:-}}" = gh-login ] && exit 1; touch {self.log}/authed ;;
"api "*)
	[ "${{FAIL:-}}" = gh-api ] && exit 1
	case " $* " in
	*" --hostname github.com "*) ;;
	*) [ -z "${{GH_HOST:-}}" ] || {{ echo "error connecting to $GH_HOST" >&2; exit 1; }} ;;
	esac
	cat {self.setup_tarball} ;;
esac""",
        )
        write_executable(
            self.stubs / "tar",
            f'[ "${{FAIL:-}}" = tar ] && exit 1\nexec {TAR} "$@"',
        )

    def platform(self, os_name: str, arch: str, version: str) -> None:
        write_executable(
            self.stubs / "uname",
            f"""\
[ "${{FAIL:-}}" = uname ] && exit 1
case "$1" in -s) echo {os_name} ;; -m) echo {arch} ;; esac""",
        )
        write_executable(
            self.stubs / "sw_vers",
            f'[ "${{FAIL:-}}" = sw_vers ] && exit 1\necho {version}',
        )

    def mise_release(self, version: str) -> None:
        write_executable(self.release, self.fake_mise(version))

    def fake_mise(self, version: str) -> str:
        return f"""\
[ "$1" = --version ] && echo "{version} macos-arm64 (2026-12-07)" && exit
dir=$2
shift 2
echo "$dir $*" >> {self.log}/mise
case "$1" in
install)
	[ "${{FAIL:-}}" = mise ] && exit 1
	shift
	named=""
	for arg; do case "$arg" in -*) ;; *) named=1 ;; esac; done
	[ -n "$named" ] || [ ! -d "$HOME/.config/mise/conf.d" ] || {{
		echo "mise ERROR uv@0.13.13 is not in the lockfile" >&2
		exit 1
	}}
	cp "$dir/mise.lock" {self.log}/mise.lock ;;
which) echo {self.stubs}/gh ;;
esac"""

    def installed_mise(self, version: str) -> Path:
        mise = self.home / ".local/bin/mise"
        mise.parent.mkdir(parents=True)
        write_executable(mise, self.fake_mise(version))
        return mise

    def write_setup_tarball(self) -> None:
        body = f'#!/bin/sh\nprintf "%s\\n" "$0" "$@" > {self.log}/handoff\n'
        with tarfile.open(self.setup_tarball, "w:gz") as tar:
            info = tarfile.TarInfo("getsentry-setup-0123abc/install.sh")
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body.encode()))

    def read(self, name: str) -> str:
        path = self.log / name
        return path.read_text() if path.exists() else ""

    def run(
        self, *args: str, tty: bool = False, **env: str
    ) -> subprocess.CompletedProcess[str]:
        # start_new_session drops the controlling terminal, so /dev/tty
        # cannot be opened; a pty on stdin is the only terminal.
        primary, secondary = os.openpty() if tty else (None, None)
        try:
            return subprocess.run(
                (SHELL, str(self.setup_sh), *args),
                stdin=secondary if tty else subprocess.DEVNULL,
                capture_output=True,
                text=True,
                env={"PATH": "/usr/bin:/bin", "HOME": str(self.home), **env},
                start_new_session=True,
                check=False,
            )
        finally:
            for fd in (primary, secondary):
                if fd is not None:
                    os.close(fd)

    def leftovers(self) -> list[str]:
        return sorted(
            str(p.relative_to(self.home))
            for p in self.home.rglob(".*")
            if p.name.startswith((".mise-download.", ".src."))
        )


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


def test_fresh_install_logs_in_and_hands_off_to_setup(machine: Machine) -> None:
    result = machine.run("--only", "github", tty=True)
    assert result.returncode == 0, result.stderr

    assert machine.read("curl") == f"{MISE_URL}\n"
    owned = machine.home / ".local/share/sentry-setup/bootstrap"
    assert machine.read("mise").splitlines() == [
        f"{owned} install --locked --quiet aqua:cli/cli",
        f"{owned} which gh",
    ]
    assert GH_CHECKSUM in machine.read("mise.lock")
    assert machine.read("gh").splitlines() == [
        "auth status --hostname github.com",
        LOGIN,
        f"api --hostname github.com repos/getsentry/setup/tarball/{SETUP_REF}",
    ]
    src = machine.home / ".local/share/sentry-setup/src"
    assert machine.read("handoff").splitlines() == [
        f"{src}/install.sh",
        "--only",
        "github",
    ]
    assert machine.leftovers() == []
    assert NOT_A_SHA not in result.stderr
    instructions = (
        machine.home / ".local/lib/mise/mise-self-update-instructions.toml"
    )
    assert "pins mise 2026.12.8 by sha256" in instructions.read_text()


def test_default_setup_ref_is_a_full_commit_sha() -> None:
    assert re.fullmatch(r"[0-9a-f]{40}", SETUP_REF), SETUP_REF


def test_setup_ref_override_with_a_commit_sha(machine: Machine) -> None:
    sha = "0123456789abcdef0123456789abcdef01234567"
    result = machine.run(GH_TOKEN="t", SENTRY_SETUP_REF=sha)
    assert result.returncode == 0, result.stderr
    assert f"tarball/{sha}" in machine.read("gh")
    assert NOT_A_SHA not in result.stderr


@pytest.mark.parametrize("ref", ["main", SETUP_REF[:7], SETUP_REF.upper()])
def test_setup_ref_override_that_is_not_a_full_sha_warns(
    machine: Machine, ref: str
) -> None:
    result = machine.run(GH_TOKEN="t", SENTRY_SETUP_REF=ref)
    assert result.returncode == 0, result.stderr
    assert f"tarball/{ref}" in machine.read("gh")
    assert f"SENTRY_SETUP_REF={ref} {NOT_A_SHA}" in result.stderr


def test_rerun_keeps_mise_and_login_and_replaces_setup(
    machine: Machine,
) -> None:
    assert machine.run(tty=True).returncode == 0
    src = machine.home / ".local/share/sentry-setup/src"
    (src / "stale").write_text("")

    result = machine.run(tty=True, FAIL="curl")
    assert result.returncode == 0, result.stderr
    assert machine.read("gh").count("auth login") == 1
    assert not (src / "stale").exists()
    assert (src / "install.sh").exists()


def test_global_mise_tools_outside_the_lockfile_do_not_fail(
    machine: Machine,
) -> None:
    # Without a tool argument, `mise install --locked` installs every tool in
    # the config hierarchy, such as the uv that getsentry/setup adds here.
    conf_d = machine.home / ".config/mise/conf.d"
    conf_d.mkdir(parents=True)
    (conf_d / "sentry-setup.toml").write_text('[tools]\nuv = "0.13.13"\n')
    result = machine.run(tty=True)
    assert result.returncode == 0, result.stderr
    assert machine.read("handoff")


def test_gh_host_does_not_redirect_the_download(machine: Machine) -> None:
    result = machine.run(tty=True, GH_HOST="ghe.example.test")
    assert result.returncode == 0, result.stderr
    assert machine.read("handoff")


def test_ignores_tools_on_the_callers_path(tmp_path: Path) -> None:
    user_bin = tmp_path / "bin"
    user_bin.mkdir()
    called = tmp_path / "called"
    for name in ("uname", "sw_vers", "awk", "mkdir", "curl", "sha256sum"):
        write_executable(user_bin / name, f"echo {name} >> {called}\nexit 97")
    # HOME is a file, so on a real Mac the run stops at mkdir before any
    # download; elsewhere it stops at the platform check.
    home = tmp_path / "home"
    home.write_text("")
    result = subprocess.run(
        (SHELL, str(SETUP_SH)),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env={"PATH": f"{user_bin}:/usr/bin:/bin", "HOME": str(home)},
        start_new_session=True,
        check=False,
    )
    assert result.returncode != 0
    assert not called.exists(), called.read_text()


def test_ci_token_skips_login_without_a_terminal(machine: Machine) -> None:
    result = machine.run(GH_TOKEN="t", SENTRY_SETUP_REF="jstack/uv-python")
    assert result.returncode == 0, result.stderr
    assert machine.read("gh").splitlines() == [
        "auth status --hostname github.com",
        "api --hostname github.com repos/getsentry/setup/tarball/jstack/uv-python",
    ]
    assert machine.read("handoff")


def test_piped_run_reads_the_script_from_stdin(machine: Machine) -> None:
    result = subprocess.run(
        (SHELL, "-s", "--", "--only", "github"),
        input=machine.script,
        capture_output=True,
        text=True,
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": str(machine.home),
            "GH_TOKEN": "t",
        },
        start_new_session=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert machine.read("handoff").splitlines()[1:] == ["--only", "github"]


def test_login_needs_a_terminal(machine: Machine) -> None:
    result = machine.run()
    assert result.returncode == 1
    assert "no terminal to log in from" in result.stderr
    assert "auth login" not in machine.read("gh")
    assert not (machine.home / ".local/share/sentry-setup/src").exists()


@pytest.mark.parametrize(
    ("os_name", "arch", "version", "message"),
    [
        ("Linux", "x86_64", "0", "macOS only, not Linux"),
        ("Darwin", "x86_64", "26.2", "Apple silicon only, not x86_64"),
        ("Darwin", "arm64", "15.7", "macOS 26 or newer is required, not 15.7"),
    ],
)
def test_rejects_unsupported_platforms(
    machine: Machine, os_name: str, arch: str, version: str, message: str
) -> None:
    machine.platform(os_name, arch, version)
    result = machine.run(tty=True)
    assert result.returncode == 1
    assert message in result.stderr
    assert list(machine.home.iterdir()) == []


def test_keeps_the_pinned_mise(machine: Machine) -> None:
    machine.installed_mise("2026.12.8")
    result = machine.run(tty=True, FAIL="curl")
    assert result.returncode == 0, result.stderr
    assert machine.read("curl") == ""


@pytest.mark.parametrize("version", ["2025.1.0", "2027.1.0"])
def test_replaces_any_other_mise(machine: Machine, version: str) -> None:
    mise = machine.installed_mise(version)
    result = machine.run(tty=True)
    assert result.returncode == 0, result.stderr
    assert machine.read("curl") == f"{MISE_URL}\n"
    assert mise.read_text() == machine.release.read_text()


def test_checksum_mismatch_keeps_the_old_mise(machine: Machine) -> None:
    mise = machine.installed_mise("2025.1.0")
    old = mise.read_text()
    result = machine.run(tty=True, FAIL="sha256sum-mismatch")
    assert result.returncode == 1
    assert "mise checksum mismatch" in result.stderr
    assert mise.read_text() == old
    assert machine.leftovers() == []


@pytest.mark.parametrize(
    ("failing", "mise_installed"),
    [
        ("uname", False),
        ("sw_vers", False),
        ("curl", False),
        ("sha256sum", False),
        ("mise", True),
        ("gh-login", True),
        ("gh-api", True),
        ("tar", True),
    ],
)
def test_a_failing_command_leaves_no_partial_install(
    machine: Machine, failing: str, mise_installed: bool
) -> None:
    result = machine.run(tty=True, FAIL=failing)
    assert result.returncode != 0
    assert (machine.home / ".local/bin/mise").exists() == mise_installed
    assert not (machine.home / ".local/share/sentry-setup/src").exists()
    assert machine.leftovers() == []
    assert machine.read("handoff") == ""


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_signal_during_download_removes_it_and_dies_by_the_signal(
    machine: Machine, sig: signal.Signals
) -> None:
    result = machine.run(tty=True, FAIL=f"curl-{sig.name.removeprefix('SIG')}")
    assert result.returncode == -sig
    assert not (machine.home / ".local/bin/mise").exists()
    assert machine.leftovers() == []


@pytest.mark.parametrize("failing", ["gh-api", "tar"])
def test_failed_download_keeps_the_previous_setup(
    machine: Machine, failing: str
) -> None:
    assert machine.run(tty=True).returncode == 0
    (machine.log / "handoff").unlink()
    src = machine.home / ".local/share/sentry-setup/src"
    (src / "previous").write_text("")

    result = machine.run(tty=True, FAIL=failing)
    assert result.returncode != 0
    assert (src / "previous").exists()
    assert machine.leftovers() == []
    assert machine.read("handoff") == ""
