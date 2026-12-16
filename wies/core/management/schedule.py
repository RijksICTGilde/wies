"""Schedules for background Tasks: declared on a TaskCommand, run by ``db_worker``.

The schedule lives in memory. A run that falls while the worker is down is
skipped, not caught up.
"""

import datetime as dt
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.core import management

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator


@dataclass(frozen=True)
class Daily:
    """Once a day at a fixed UTC time."""

    at: dt.time
    timeout_minutes: int = 5

    def next_run(self, now: dt.datetime) -> dt.datetime:
        """Today's run, or tomorrow's once today's has passed."""
        today = dt.datetime.combine(now.date(), self.at)
        return today if now < today else today + dt.timedelta(days=1)


def daily(*, hour: int, minute: int = 0, timeout_minutes: int = 5):
    """Class decorator: queue this TaskCommand every day at ``hour:minute`` UTC."""

    def decorator(cls):
        cls.schedule = Daily(dt.time(hour, minute, tzinfo=dt.UTC), timeout_minutes)
        return cls

    return decorator


class Scheduler:
    """Tracks the next run per command and hands out the commands that are due."""

    def __init__(self, schedules: dict[str, Daily], now: dt.datetime):
        self.schedules = schedules
        self._next_runs = {command: schedule.next_run(now) for command, schedule in schedules.items()}

    @classmethod
    def for_commands(cls, commands: Iterable[str], now: dt.datetime) -> Scheduler:
        """Collect the schedules the given TaskCommands declare with ``@daily``."""
        schedules = {}
        for command in commands:
            schedule = management.load_command_class("wies.core", command).schedule
            if schedule is not None:
                schedules[command] = schedule
        return cls(schedules, now)

    def due(self, now: dt.datetime) -> Iterator[str]:
        """Yield each command whose run has come, advancing it before it is handed out.

        Advancing first means a caller that fails on a command does not get it
        again on the next tick.
        """
        for command, next_run in self._next_runs.items():
            if now >= next_run:
                self._next_runs[command] = self.schedules[command].next_run(now)
                yield command
