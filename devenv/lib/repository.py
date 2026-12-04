from __future__ import annotations

import os.path
import platform
from configparser import ConfigParser
from importlib import metadata

from devenv import constants
from devenv.lib import reinstall
from devenv.lib.config import get_config
from devenv.lib.fs import ensure_binroot


class Repository:
    def __init__(self, root: str) -> None:
        self.path = root
        self.name = os.path.basename(root)

        # .devenv may exist but not be config_path because .devenv/bin is hard-coded, so we check for config.ini
        if os.path.exists(f"{root}/.devenv/config.ini"):
            self.config_path = f"{root}/.devenv"
        # devenv _may_ exist but not be config_path because devenv has a devenv module, so we check for config.ini
        elif os.path.exists(f"{root}/devenv/config.ini"):
            self.config_path = f"{root}/devenv"
        else:
            # new default config_path is .devenv
            self.config_path = f"{root}/.devenv"

    def __repr__(self) -> str:
        return f"Repository: {self.name}"

    def ensure_binroot(self) -> None:
        ensure_binroot(self.path)

    def config(self) -> ConfigParser:
        return get_config(f"{self.config_path}/config.ini")

    def has_mise_config(self) -> bool:
        return any(
            os.path.isfile(f"{self.path}/{filename}")
            for filename in (
                "mise.toml",
                ".mise.toml",
                "mise/config.toml",
                ".mise/config.toml",
                ".config/mise.toml",
                ".config/mise/config.toml",
                ".config/mise/mise.toml",
            )
        )

    def check_minimum_version(self) -> None:
        version = metadata.version("sentry-devenv")

        cfg = self.config()
        try:
            minimum_version = cfg["devenv"]["minimum_version"]
        except KeyError:
            return

        parsed_version = tuple(map(int, version.split(".")))
        parsed_minimum_version = tuple(map(int, minimum_version.split(".")))

        if parsed_version < parsed_minimum_version:
            py = platform.python_version()
            raise SystemExit(f"""
Your devenv version ({version}) doesn't meet the
minimum version ({minimum_version}) defined in the repo config.
This devenv is running Python {py}.

Update the global devenv, then sync again:

{constants.root}/bin/devenv update {minimum_version}
{constants.root}/bin/devenv sync

That update installs into the current virtualenv. If it reports that
{minimum_version} requires a newer Python than {py}, reinstall devenv
and then sync:

{reinstall.instructions()}
""")
