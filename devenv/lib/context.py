from __future__ import annotations

from typing import NotRequired
from typing import TypedDict

from devenv.lib.repository import Repository


class Context(TypedDict):
    config_path: str
    code_root: str
    repo: Repository | None
    report_errors: NotRequired[bool]
