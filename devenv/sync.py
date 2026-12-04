from __future__ import annotations

import contextlib
import importlib.util
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence

from devenv import constants
from devenv.constants import troubleshooting_help
from devenv.lib import mise
from devenv.lib import proc
from devenv.lib.context import Context
from devenv.lib.modules import DevModuleInfo
from devenv.lib.modules import require_repo
from devenv.lib.repository import Repository


def _run_hook(repo: Repository, coderoot: str) -> int:
    spec = importlib.util.spec_from_file_location(
        "sync", f"{repo.config_path}/sync.py"
    )

    module = importlib.util.module_from_spec(spec)  # type: ignore
    spec.loader.exec_module(module)  # type: ignore

    context_compat = {
        "reporoot": repo.path,
        "repo": repo.name,
        "coderoot": coderoot,
    }

    with contextlib.chdir(repo.path):
        rc = module.main(context_compat)
        if rc != 0:
            print(troubleshooting_help)
        return rc  # type: ignore


def _sync_with_mise(repo: Repository, context: Context, has_hook: bool) -> int:
    binary = mise.ensure(repo.path)
    commands: list[tuple[str, ...]] = [(binary, "install")]
    if has_hook:
        hook = (sys.executable, "-P", "-m", "devenv.sync", context["code_root"])
        if context.get("report_errors"):
            hook += ("--report-errors",)
        commands.append((binary, "exec", "--", *hook))

    env = {**constants.user_environ, **proc.base_env}
    # Fetch can inherit another checkout's mise from direnv. A hook calling
    # mise by name should get the same one that launched it.
    bindir = os.path.dirname(binary)
    path_mise = shutil.which("mise", path=env["PATH"])
    if path_mise is None:
        env["PATH"] += os.pathsep + bindir
    elif os.path.abspath(path_mise) != binary:
        env["PATH"] = bindir + os.pathsep + env["PATH"]
    for cmd in commands:
        if constants.DEBUG:
            proc.xtrace(cmd)
        sys.stdout.flush()
        rc = subprocess.run(cmd, cwd=repo.path, env=env).returncode
        if rc:
            return rc
    return 0


@require_repo
def main(context: Context, argv: Sequence[str] | None = None) -> int:
    repo = context["repo"]
    assert repo is not None

    use_mise = repo.has_mise_config()
    has_hook = os.path.isfile(f"{repo.config_path}/sync.py")
    if not (use_mise or has_hook):
        print(f"{repo.config_path}/sync.py not found!")
        return 1

    repo.check_minimum_version()
    if use_mise:
        return _sync_with_mise(repo, context, has_hook)
    return _run_hook(repo, context["code_root"])


module_info = DevModuleInfo(
    action=main, name=__name__, command="sync", help="Resyncs the environment."
)


if __name__ == "__main__":
    if sys.argv[2:] == ["--report-errors"]:
        from devenv.main import init_sentry_sdk

        init_sentry_sdk()
    # mise exec starts this interpreter with the repo's environment already
    # loaded. Keep its tool paths ahead of the global bins passed to mise.
    proc.base_path = proc.base_env["PATH"] = os.environ["PATH"]
    raise SystemExit(_run_hook(Repository(os.getcwd()), sys.argv[1]))
