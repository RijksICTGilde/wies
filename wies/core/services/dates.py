"""Date display for Wies, shared by templates and Python-built texts."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from django.utils.formats import date_format

if TYPE_CHECKING:
    from datetime import datetime

    from wies.core.models import Service

NL_TIMEZONE = ZoneInfo("Europe/Amsterdam")


def local_day(moment: datetime) -> str:
    """The day a stored moment (UTC) fell on in the Netherlands, as "3 nov"."""
    return datum_nl(moment.astimezone(NL_TIMEZONE).date(), "j b")


def datum_nl(datum, fmt="j b Y"):
    """THE date display for Wies, via Django's nl-nl localization.

    House style: months are always three letters, lowercase ('b' → "11 nov
    2024"). Callers only choose which parts to show (e.g. "b Y" for month +
    year on cards); they don't restyle the month.
    """
    if datum is None:
        return "?"
    if isinstance(datum, str):
        try:
            datum = date.fromisoformat(datum)
        except ValueError:
            return datum
    return date_format(datum, fmt)


def date_range_text(start: date | None, end: date | None) -> str:
    """A period in words: "1 jan 2026 t/m 30 jun 2026", "Vanaf 1 jan 2026" or
    "t/m 30 jun 2026"; empty without either date."""
    if start and end:
        return f"{datum_nl(start)} t/m {datum_nl(end)}"
    if start:
        return f"Vanaf {datum_nl(start)}"
    if end:
        return f"t/m {datum_nl(end)}"
    return ""


def request_period_text(service: Service) -> str:
    """The period of an aanvraag in words: dates where known, otherwise "Per
    direct" for the start and the duration for the end. Empty without either."""
    end = service.end_date
    if service.starts_immediately:
        period = f"Per direct t/m {datum_nl(end)}" if end else "Per direct"
    else:
        period = date_range_text(service.start_date, end)
    if end or not service.duration_months:
        return period
    duration = service.get_duration_months_display()
    return f"{period}, voor {duration}" if period else f"Voor {duration}"
