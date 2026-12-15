"""Linking an opdracht entered by hand in Wies to the same opdracht from the OTYS upload.

The OTYS opdracht stays: the upload keeps it up to date. What only the Wies one holds
moves over, and the Wies one goes.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass

from django.db import transaction

from wies.core.models import Assignment, Colleague, Placement, Service
from wies.core.services.assignments import move_service
from wies.core.services.events import create_event
from wies.core.services.placements import IMPORT_SOURCE

_WIES_SOURCES = ("wies", "")


@dataclass(frozen=True)
class LinkProposal:
    manual: Assignment
    imported: Assignment
    shared: list[Colleague]


def find_link_proposals() -> list[LinkProposal]:
    """For each Wies opdracht, the OTYS opdracht it shares the most placed colleagues
    with, among those whose period overlaps; a tie goes to the oldest."""
    colleagues: dict[int, set[int]] = defaultdict(set)
    placements = Placement.objects.filter(service__assignment__source__in=(*_WIES_SOURCES, IMPORT_SOURCE)).values_list(
        "service__assignment_id", "colleague_id"
    )
    for assignment_id, colleague_id in placements:
        colleagues[assignment_id].add(colleague_id)

    assignments = Assignment.objects.in_bulk(colleagues.keys())
    manual = [a for a in assignments.values() if a.source in _WIES_SOURCES]
    imported = sorted((a for a in assignments.values() if a.source == IMPORT_SOURCE), key=lambda a: a.id)

    pairs = []
    for wies in sorted(manual, key=lambda a: a.name.lower()):
        best, best_shared = None, set()
        for otys in imported:
            shared = colleagues[wies.id] & colleagues[otys.id]
            if len(shared) > len(best_shared) and _overlap(wies, otys):
                best, best_shared = otys, shared
        if best is not None:
            pairs.append((wies, best, best_shared))

    names = Colleague.objects.in_bulk({cid for _, _, shared in pairs for cid in shared})
    return [
        LinkProposal(wies, otys, sorted((names[cid] for cid in shared), key=lambda c: c.name))
        for wies, otys, shared in pairs
    ]


def _overlap(a: Assignment, b: Assignment) -> bool:
    """Whether the periods overlap; an open start or end runs on indefinitely."""
    return (a.start_date or dt.date.min) <= (b.end_date or dt.date.max) and (b.start_date or dt.date.min) <= (
        a.end_date or dt.date.max
    )


def link_plan(manual: Assignment, imported: Assignment) -> dict:
    """What linking does, as the preview spells it out: whether the description moves
    over, and per placement (or aanvraag) of the Wies opdracht what happens to it."""
    by_colleague = _otys_service_by_colleague(imported)
    rows = []
    for service in manual.services.all():
        placements = _one_per_colleague(service)
        if not placements:
            rows.append({"consultant": "Aanvraag", "vacant": True, "action": _MOVES})
        for placement in placements:
            twin = by_colleague.get(placement.colleague_id)
            if twin is None:
                action = _MOVES
            else:
                taken = [_LABELS[field] for field in _fills_in(service, twin)]
                action = f"Staat al in OTYS; {' en '.join(taken)} gaan over" if taken else "Staat al in OTYS"
            rows.append({"consultant": placement.colleague.name, "vacant": False, "action": action})
    return {"takes_description": bool(manual.extra_info and not imported.extra_info), "rows": rows}


@transaction.atomic
def link_manual_to_imported(manual: Assignment, imported: Assignment, user, request=None) -> None:
    """Carries what only ``manual`` holds over to ``imported`` and deletes ``manual``.

    A colleague placed on both keeps the OTYS placement, whose row takes the Taken
    and hours of the Wies row where OTYS has none. Every other placement and aanvraag
    moves over; it is no OTYS row, so the next upload leaves it alone.
    """
    if manual.extra_info and not imported.extra_info:
        imported.extra_info = manual.extra_info
        imported.save(update_fields=["extra_info"])
    by_colleague = _otys_service_by_colleague(imported)
    for service in manual.services.all():
        placements = list(service.placements.all())
        doubled = [placement for placement in placements if placement.colleague_id in by_colleague]
        for placement in doubled:
            twin = by_colleague[placement.colleague_id]
            fields = _fills_in(service, twin)
            for field in fields:
                setattr(twin, field, getattr(service, field))
            if fields:
                twin.save(update_fields=fields)
        if placements and len(doubled) == len(placements):
            continue  # Everyone on it is on OTYS already: the row goes with the Wies opdracht.
        for placement in doubled:
            placement.delete()
        move_service(service, imported)
    create_event(
        object_type="Assignment",
        action="update",
        source="user",
        object_id=imported.id,
        user=user,
        request=request,
        context={"linked_from": manual.name},
    )
    manual.delete()


_MOVES = "Verhuist naar de OTYS-opdracht"
_LABELS = {"description": "de taken", "hours_per_week": "de uren"}


def _otys_service_by_colleague(imported: Assignment) -> dict[int, Service]:
    return {
        placement.colleague_id: service for service in imported.services.all() for placement in service.placements.all()
    }


def _one_per_colleague(service: Service) -> list[Placement]:
    """A row's placements, one per colleague: an earlier and a later stint read as one line."""
    return list({placement.colleague_id: placement for placement in service.placements.all()}.values())


def _fills_in(service: Service, twin: Service) -> list[str]:
    """The fields the Wies row fills in on its OTYS twin: those OTYS leaves empty."""
    fields = []
    if service.description and not twin.description:
        fields.append("description")
    if service.hours_per_week and twin.hours_per_week is None:
        fields.append("hours_per_week")
    return fields
