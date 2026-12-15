from __future__ import annotations

import contextlib
import importlib.util
import json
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


def run_hook(repo: Repository, coderoot: str) -> int:
    """Run the repo's sync.py in this process."""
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
    binary = mise.ensure()
    env = {**constants.user_environ, **proc.base_env}
    # A hook or setup task that calls mise by name gets the mise devenv runs.
    bindir = os.path.dirname(binary)
    path_mise = shutil.which("mise", path=env["PATH"])
    if path_mise is None:
        env["PATH"] += os.pathsep + bindir
    elif os.path.abspath(path_mise) != binary:
        env["PATH"] = bindir + os.pathsep + env["PATH"]

    rc = _run(binary, "install", reporoot=repo.path, env=env)
    if rc:
        return rc
    if has_hook:
        hook = (sys.executable, "-P", "-m", "devenv.sync_hook")
        hook += ("--coderoot", context["code_root"])
        return _run(binary, "exec", "--", *hook, reporoot=repo.path, env=env)
    # mise install trusted the config, so mise can read its tasks now.
    if _repo_defines_setup(binary, repo.path, env):
        return _run(binary, "run", "setup", reporoot=repo.path, env=env)
    return 0


def _run(*cmd: str, reporoot: str, env: dict[str, str]) -> int:
    if constants.DEBUG:
        proc.xtrace(cmd)
    sys.stdout.flush()
    return subprocess.run(cmd, cwd=reporoot, env=env).returncode


def _repo_defines_setup(
    binary: str, reporoot: str, env: dict[str, str]
) -> bool:
    # mise also resolves tasks from global and parent configs. Run setup
    # only when the task that mise would run comes from this checkout.
    cmd = (binary, "tasks", "ls", "--json", "--hidden")
    result = subprocess.run(
        cmd, cwd=reporoot, env=env, stdout=subprocess.PIPE, text=True
    )
    try:
        if result.returncode:
            raise ValueError(f"exit code {result.returncode}")
        tasks = json.loads(result.stdout)
        sources = [task["source"] for task in tasks if task["name"] == "setup"]
    except (ValueError, KeyError, TypeError) as e:
        raise SystemExit(
            f"devenv cannot tell whether {reporoot} defines a setup task: "
            f"`{proc.quote(cmd)}` failed ({e}). Fix the error above, then "
            "run devenv sync again."
        ) from None
    root = os.path.realpath(reporoot)
    return any(
        os.path.commonpath((root, os.path.realpath(source))) == root
        for source in sources
    )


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
    return run_hook(repo, context["code_root"])


module_info = DevModuleInfo(
    action=main, name=__name__, command="sync", help="Resyncs the environment."
)
