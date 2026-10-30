"""Importing this package registers every tool in tools.base.REGISTRY."""
from friday.tools import browser, files, memory, research, system, vault, whatsapp  # noqa: F401
from friday.tools.base import REGISTRY  # noqa: F401
from friday import routines  # noqa: F401,E402  (registers run_routine / list_routines)
