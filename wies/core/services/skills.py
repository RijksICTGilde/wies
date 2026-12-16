"""Opdrachtrollen (``Skill``): renaming, merging and deleting them on Beheer.

A role lives on the ``Service``, so a placement and an aanvraag both carry it
there. Nothing hides a service from the ORM, so moving the services moves the
ended, future and otherwise hidden placements along with the visible ones.

Every opdracht whose role changes gets a team event on its timeline, as if its
team had been edited. Events from before keep the role's name as it was then.
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, QuerySet

from wies.core.models import WIES_SOURCES, Assignment, Colleague, Service, Skill
from wies.core.services.assignments import member_audit_event

if TYPE_CHECKING:
    from wies.core.forms import SkillNameForm


def _otys_services() -> QuerySet[Service]:
    """Services another system keeps (OTYS): all on an OTYS opdracht, and those the
    import adds to a Wies opdracht. Same line as ``WIES_SOURCED`` in permission_engine."""
    return Service.objects.exclude(Q(source__in=WIES_SOURCES) & Q(assignment__source__in=WIES_SOURCES))


def annotate_skill_usage(qs: QuerySet[Skill]) -> QuerySet[Skill]:
    """Adds ``service_count`` (any use at all), ``placement_count``,
    ``request_count`` (open, unfilled roles) and ``is_locked``.

    Unlike the Aanvragen list this counts the opdrachten of excluded
    organisations too: a merge moves those as well."""
    return qs.annotate(
        service_count=Count("services", distinct=True),
        placement_count=Count("services__placements", distinct=True),
        request_count=Count(
            "services",
            filter=Q(services__status="OPEN", services__placements__isnull=True),
            distinct=True,
        ),
        is_locked=Exists(_otys_services().filter(skill=OuterRef("pk"))),
    )


def usage_text(skill: Skill) -> str:
    """The usage line on Beheer, such as "3 plaatsingen · 1 aanvraag", from
    ``annotate_skill_usage``. A role only on closed, never-filled roles still
    says it is in use."""
    if not skill.service_count:
        return "Niet in gebruik"
    parts = []
    if skill.placement_count:
        parts.append(f"{skill.placement_count} {'plaatsing' if skill.placement_count == 1 else 'plaatsingen'}")
    if skill.request_count:
        parts.append(f"{skill.request_count} {'aanvraag' if skill.request_count == 1 else 'aanvragen'}")
    return " · ".join(parts) or "Alleen in afgesloten aanvragen"


def skill_is_locked(skill: Skill) -> bool:
    """Whether the role is on an opdracht from OTYS. Those records are not
    Wies's to change, so the role is neither renamed, merged away nor deleted
    here."""
    return _otys_services().filter(skill=skill).exists()


@contextmanager
def _audited(skill: Skill, request):
    """Records the change made inside the block on the timeline of every
    opdracht that uses ``skill``, all in one transaction."""
    with ExitStack() as stack:
        for assignment in Assignment.objects.filter(services__skill=skill).distinct():
            stack.enter_context(member_audit_event(request, assignment))
        yield


def rename_skill(form: SkillNameForm, request) -> Skill:
    with transaction.atomic(), _audited(form.instance, request):
        return form.save()


def merge_skill(source: Skill, target: Skill, request) -> None:
    """Moves every use of ``source`` to ``target`` and deletes ``source``."""
    if source.pk == target.pk:
        msg = "A role cannot be merged with itself."
        raise ValueError(msg)
    if skill_is_locked(source):
        msg = "A role used on an opdracht from OTYS cannot be merged away."
        raise ValueError(msg)
    with transaction.atomic(), _audited(source, request):
        Service.objects.filter(skill=source).update(skill=target)
        through = Colleague.skills.through
        colleague_ids = through.objects.filter(skill=source).values_list("colleague_id", flat=True)
        through.objects.bulk_create(
            [through(colleague_id=cid, skill=target) for cid in colleague_ids],
            ignore_conflicts=True,
        )
        source.delete()
