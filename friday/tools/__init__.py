"""Importing this package registers every tool in tools.base.REGISTRY.

Plugins (Phase 25): every module in friday/tools/ and friday/plugins/ is imported automatically, so a new tool is
one file with @tool(...) and a test. Registering a tool never makes it callable: the gate denies any tool that has
no tier in config/policy.yaml, which only the user changes.
"""
import importlib
import pkgutil

from friday.tools.base import REGISTRY  # noqa: F401


def _load(package: str) -> None:
    pkg = importlib.import_module(package)
    for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda i: i.name):
        if not info.name.startswith("_") and info.name != "base":
            importlib.import_module(f"{package}.{info.name}")


_load("friday.tools")
from friday import backup, routines, schedules  # noqa: F401,E402  (backup_*, run_routine, schedule_* tools)
_load("friday.plugins")
