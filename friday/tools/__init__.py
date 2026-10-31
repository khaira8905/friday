"""Importing this package registers every tool in tools.base.REGISTRY."""
from friday.tools import (browser, desktop, files, gmail, memory, messages, phone, research, screen,  # noqa: F401
                          system, vault, whatsapp)
from friday.tools.base import REGISTRY  # noqa: F401
from friday import routines  # noqa: F401,E402  (registers run_routine / list_routines)
from friday import schedules  # noqa: F401,E402  (registers list_schedules / schedule_add / schedule_remove)
from friday.tools import extras  # noqa: F401,E402  (Phase 24: reminders, notes, clipboard, OCR, media, briefing)
