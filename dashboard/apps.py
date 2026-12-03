import os
import sys

from django.apps import AppConfig


def _noreload() -> bool:
    return any(arg.startswith("--noreload") for arg in sys.argv)


def _should_start_listener() -> bool:
    if "runserver" not in sys.argv:
        return False
    if os.environ.get("RUN_MAIN") == "false":
        return False

    # Avec autoreload Django, seul le process enfant sert réellement.
    if os.environ.get("RUN_MAIN") is None and not _noreload():
        return False

    return True


class DashboardConfig(AppConfig):
    name = "dashboard"

    def ready(self) -> None:
        if not _should_start_listener():
            return

        from .telemetry import start_listener

        start_listener()
