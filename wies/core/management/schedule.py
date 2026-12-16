"""Cron schedules for background Tasks: declared on a TaskCommand, run by ``db_worker``.

The schedule lives in memory. A run that falls while the worker is down is
skipped, not caught up.
"""

import datetime as dt
import logging
from typing import TYPE_CHECKING

from django.core import management
from django.utils import timezone

from wies.core.services.tasks import create_task, has_active_task

if TYPE_CHECKING:
    from collections.abc import Iterable

logger = logging.getLogger(__name__)

# (low, high) per field: minute, hour, day of month, month, day of week (0 and 7 are Sunday).
FIELD_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


class Cron:
    """A standard five-field cron expression in UTC: ``*``, numbers, lists, ranges and ``/`` steps."""

    def __init__(self, expression: str):
        fields = expression.split()
        if len(fields) != len(FIELD_RANGES):
            msg = f"Invalid cron expression {expression!r}, expected 5 fields"
            raise ValueError(msg)
        self.expression = expression
        self.minutes, self.hours, self.days, self.months, weekdays = (
            self._parse_field(field, low, high) for field, (low, high) in zip(fields, FIELD_RANGES, strict=True)
        )
        self.weekdays = {day % 7 for day in weekdays}
        # Cron's rule: when both day fields are restricted, either one matching is enough.
        self.days_either = not fields[2].startswith("*") and not fields[4].startswith("*")

    @staticmethod
    def _parse_field(field: str, low: int, high: int) -> set[int]:
        values = set()
        for item in field.split(","):
            item_values = Cron._parse_item(item, low, high)
            if item_values is None:
                msg = f"Invalid cron field {field!r}, expected values in {low}-{high}"
                raise ValueError(msg)
            values.update(item_values)
        return values

    @staticmethod
    def _parse_item(item: str, low: int, high: int) -> range | None:
        spec, _, step = item.partition("/")
        try:
            if spec == "*":
                start, end = low, high
            elif "-" in spec:
                start, end = (int(part) for part in spec.split("-", 1))
            else:
                start = int(spec)
                end = high if step else start
            step_size = int(step) if step else 1
        except ValueError:
            return None
        if not low <= start <= end <= high or step_size < 1:
            return None
        return range(start, end + 1, step_size)

    def matches(self, moment: dt.datetime) -> bool:
        """Whether the expression fires in the minute of ``moment`` (UTC)."""
        moment = moment.astimezone(dt.UTC)
        if moment.minute not in self.minutes or moment.hour not in self.hours or moment.month not in self.months:
            return False
        day = moment.day in self.days
        weekday = (moment.weekday() + 1) % 7 in self.weekdays
        return (day or weekday) if self.days_either else (day and weekday)

    def __eq__(self, other):
        return isinstance(other, Cron) and other.expression == self.expression

    def __hash__(self):
        return hash(self.expression)

    def __repr__(self):
        return f"Cron({self.expression!r})"


def schedule(expression: str):
    """Class decorator: have db_worker queue this TaskCommand on a cron schedule (UTC)."""
    cron = Cron(expression)

    def decorator(cls):
        cls.schedule = cron
        return cls

    return decorator


class Scheduler:
    """Queues the scheduled TaskCommands that are due; call :meth:`run` on every worker tick."""

    def __init__(self, schedules: dict[str, Cron], now: dt.datetime | None = None):
        self.schedules = schedules
        self._checked = self._minute(now or timezone.now())

    @classmethod
    def for_commands(cls, commands: Iterable[str]) -> Scheduler:
        """Collect the schedules the given TaskCommands declare with ``@schedule``."""
        schedules = {}
        for command in commands:
            cron = management.load_command_class("wies.core", command).schedule
            if cron is not None:
                schedules[command] = cron
        return cls(schedules)

    def run(self, now: dt.datetime | None = None) -> None:
        """Queue every command due in a minute since the last call.

        A task runs inside the worker loop, so a long one can stall the ticks
        past a scheduled minute; walking each minute catches that up.
        """
        until = self._minute(now or timezone.now())
        while self._checked < until:
            self._checked += dt.timedelta(minutes=1)
            for command, cron in self.schedules.items():
                if cron.matches(self._checked):
                    self._enqueue(command)

    def _enqueue(self, command: str) -> None:
        try:
            if has_active_task(command):
                logger.info("Scheduled %s skipped: one is already active", command)
                return
            create_task(command=command, created_by=None, timeout_minutes=5)
            logger.info("Scheduled %s queued", command)
        except Exception:
            # A failing enqueue must not take the worker down with it.
            logger.exception("Scheduled %s could not be queued", command)

    @staticmethod
    def _minute(moment: dt.datetime) -> dt.datetime:
        return moment.replace(second=0, microsecond=0)
