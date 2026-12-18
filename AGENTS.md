# Agent Instructions

`devenv` (PyPI: `sentry-devenv`) is Sentry's CLI and library for setting up repo dev environments. User docs are in `README.md`, which is also the PyPI long description.

## Commit attribution

AI-generated commits MUST include a `Co-Authored-By:` trailer crediting the agent and model that actually wrote them, such as the attribution your tooling provides:
```
Co-Authored-By: <agent and model> <email>
```

## Commands

- Set up: `mise run setup`. `mise.toml` pins uv, and CI's `test`, `lint`, and `build` workflows install it from `mise.lock`.
- Test: `uv run --locked pytest tests/`
- Test with coverage, as CI runs it: `uv run --locked coverage erase && uv run --locked coverage run -m pytest && uv run --locked coverage report`
- Lint, format, and type-check (ruff, ty, shellcheck): `uv run --locked prek run --all-files`
- Run your checkout against another repo: `uv run --locked --project ~/code/devenv devenv sync` from that repo's root
- Run the `bootstrap` workflow locally with `gh act`: `make test`

## Cross-repo upgrade checks

When you change devenv's internal Python pin or its Colima or Lima versions, smoke-test the installed devenv against `~/dev/sentry`. Do this before calling the upgrade complete.

- From `~/dev/sentry`, run `devenv sync` and check `devenv --version`, `.venv/bin/python --version`, `colima version`, and `limactl --version`.
- Read Sentry's `.python-version`. Devenv's internal Python pin does not set Sentry's virtualenv version.
- Run `devservices up` and confirm `devservices status` reports the needed services as healthy.
- Run a few targeted pytest tests that use those services. Confirm they use a test database, then report the commands and results.
- Do not stop, delete, or prune the developer's default Colima VM.
- Use a disposable profile only after verifying that every VM and data path is isolated.

## Invariants

- devenv's own Python is pinned to 3.13.18 in `.python-version` and `install-devenv.sh`.
- `SETUP_REF` in `setup.sh` is the full 40-character SHA of a getsentry/setup `main` commit. To bump it, use the latest `main` SHA and link that commit in the PR.
- `requires-python` in `pyproject.toml` stays a range (`>=3.13`). Repos such as sentry install devenv into their own venvs, and internal pypi must build it for every supported 3.13+. An exact pin makes the release uninstallable there.
- Use `constants.DARWIN` and `constants.LINUX` for platform checks.
- macOS gets the global tools (brew, docker CLI, colima, lima). Linux means apt-based (`dpkg` on PATH). On Linux, devenv installs no global tools, and `devenv bootstrap` exits if docker engine is missing.
- direnv, the Sentry CLI, and mise install on both macOS and Linux. mise is pinned to one version by sha256: `version` and `_assets` in `devenv/lib/mise.py`, `VERSION` and `ASSETS` in `examples/mise/devenv/sync.py` (byte-identical with the `devenv/sync.py` copies in other repos), `MISE_VERSION` and `MISE_SHA256` in `setup.sh`, the `sha256` of each `jdx/mise-action` step, and `min_version` in `mise.toml`. Bump them together. devenv runs only a mise whose sha256 matches, installs that release into its global bin otherwise, and turns off `mise self-update` there. `tests/test_sync.py` runs the real mise, so `uv run --locked pytest` needs the pinned mise on PATH. The Sentry CLI lives in its own install dir (`SENTRY_INSTALL_DIR`). Never link it into devenv's global bin: sentry's `.envrc` puts that dir ahead of `.venv/bin`, so the link would shadow the server `sentry`.
- In a repo with `mise.toml`, `devenv sync` runs mise and skips `sync.py`. That `sync.py` is `examples/mise/devenv/sync.py`, which repos copy for devenv 1.40.0 and older. It must work with only the standard library, because those releases run it in-process. Keep mise's config and task rules in mise.

## Map

- `devenv/`: one module per subcommand, registered in `devenv/main.py`
- `devenv/lib/`: library modules that repo `sync.py` scripts import
- `devenv/checks/`: builtin `devenv doctor` checks
- `tests/`: mirrors the `devenv/` layout
- `install-devenv.sh`: installer for the global devenv
- `setup.sh`: public bootstrap for new laptops that hands off to the internal getsentry/setup (work in progress)
- `ci/`: scripts for the `bootstrap` and `integration` workflows
- Releases: the `Release` workflow (`.github/workflows/release.yml`) runs craft, which calls `scripts/bump-version.sh`
