"""Shared pieces for management commands: the background-Task base class and
the destructive-actions guard.

Lives outside ``commands/`` (so Django does not treat it as a runnable command).
"""

import logging
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

if TYPE_CHECKING:
    from wies.core.management.schedule import Cron


def require_destructive_actions_enabled() -> None:
    """Refuse to run unless ``ENABLE_DESTRUCTIVE_STAFF_ACTIONS`` is on.

    The /staff/ view already checks the flag before calling a destructive
    command; checking again in the command itself means no other route (the
    db_worker, a manual ``manage.py`` run) can wipe data where the flag is off.
    """
    if not settings.ENABLE_DESTRUCTIVE_STAFF_ACTIONS:
        msg = "Destructive actions are disabled (set ENABLE_DESTRUCTIVE_STAFF_ACTIONS=true to allow)"
        raise CommandError(msg)


class TaskCommand(BaseCommand):
    """Base for management commands run as background Tasks by ``db_worker``.

    Subclasses implement :meth:`run_task` and return a JSON-serialisable payload.
    This base owns the success/failure result protocol and error logging, so
    neither the worker nor each command needs its own try/except:

    - success -> ``self.result = {"success": True, "result": <payload>}``
    - failure -> ``self.result = {"success": False, "error": <message>}`` and the
      exception is logged with its traceback (``logger.exception``), which the
      error-monitoring handler records as a single ErrorEvent with a traceback.

    Because ``handle`` always sets ``self.result``, a failing task is marked
    failed immediately instead of hanging in ``running`` until its timeout.
    """

    task_label: str = ""
    # Set with the ``@schedule`` decorator to have db_worker queue the task itself.
    schedule: Cron | None = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.result = None

    def run_task(self, *args, **options):
        """Do the work and return a JSON-serialisable success payload."""
        raise NotImplementedError

    def summarize_result(self, result: dict) -> str:
        """One-line Dutch summary of a success payload for the recent-tasks list.

        The payload shape is the command's own, so the wording lives here too
        instead of in a per-command branch in the template. Read keys with
        ``.get``: rows stored by an older version of the command still render.
        """
        return ""

    def handle(self, *args, **options):
        try:
            payload = self.run_task(*args, **options)
        except Exception as e:
            # Log against the concrete command's module so the captured ErrorEvent's
            # location is the actual task (e.g. ...commands.sync_organizations),
            # not this base module.
            logging.getLogger(self.__class__.__module__).exception("Task command failed")
            self.result = {"success": False, "error": str(e)}
        else:
            self.result = {"success": True, "result": payload}
