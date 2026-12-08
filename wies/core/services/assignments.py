from __future__ import annotations

import urllib.parse
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from wies.core.editables.assignment import AssignmentEditables
from wies.core.editables.service import ServiceEditables
from wies.core.inline_edit.audit import emit_inline_edit_audit_event
from wies.core.models import Assignment, AssignmentOrganizationUnit, Placement, Service, Skill
from wies.core.permission_engine import Verb, has_permission
from wies.core.querysets import annotate_placement_dates
from wies.core.services.events import create_event
from wies.core.services.suborganizations import get_suborganization_by_name

if TYPE_CHECKING:
    from datetime import date

    from wies.core.models import Colleague


def _resolve_skill_from_cleaned(cd: dict) -> Skill:
    """Resolves the Skill for a validated ServiceForm.

    ``skill == "__new__"`` is a sentinel, not a public_id: the Skill is
    created/reused from ``new_skill_name``. Otherwise the existing Skill is
    looked up by its public_id. A valid form always carries one of the two
    (``skill`` is required and ``clean()`` rejects ``__new__`` without a name).
    """
    skill_val = cd.get("skill", "")
    if skill_val == "__new__":
        skill, _ = Skill.objects.get_or_create(name=cd["new_skill_name"].strip())
        return skill
    return Skill.objects.get(public_id=skill_val)


@transaction.atomic
def save_service_from_form(assignment: Assignment, form) -> Service:
    """Creates or updates a single Service (and its Placement) on ``assignment``
    from a validated ServiceForm.

    ``service_public_id`` and ``placement_public_id`` round-trip existing
    Service / Placement public_ids from attacker-controllable hidden inputs; a
    public_id not belonging to this assignment raises ``ValidationError`` rather
    than silently creating rows, keeping stale-form races and malicious posts
    equally visible.

    Placement per row: ``placement_public_id`` + colleague → updated;
    ``placement_public_id`` alone → deleted (filled→aanvraag); colleague alone
    → created.
    """
    cd = form.cleaned_data
    skill = _resolve_skill_from_cleaned(cd)
    description = cd.get("description", "")
    request_fields = {
        "request_description": cd.get("request_description", ""),
        "location": cd.get("location", ""),
        "starts_immediately": cd.get("starts_immediately", False),
        "duration_months": cd.get("duration_months"),
    }
    hours_per_week = cd.get("hours_per_week")
    has_custom_period = cd.get("has_custom_period", False)
    start = cd.get("placement_start_date")
    end = cd.get("placement_end_date")
    # UUIDField.clean() yields a uuid.UUID; str() makes it safe for filter(public_id=...).
    service_public_id = str(cd["service_public_id"]) if cd.get("service_public_id") else None
    placement_public_id = str(cd["placement_public_id"]) if cd.get("placement_public_id") else None
    # "aanvraag" marks a vacancy: ignore any colleague the hidden select still
    # carries, so _apply_placement drops the placement.
    colleague = None if cd.get("is_filled") == "aanvraag" else cd.get("colleague")

    if service_public_id:
        service = assignment.services.filter(public_id=service_public_id).first()
        if service is None:
            msg = "Een of meer diensten bestaan niet meer. Herlaad de pagina en probeer opnieuw."
            raise ValidationError(msg)
        service.description = description
        for field, value in request_fields.items():
            setattr(service, field, value)
        service.skill = skill
        service.hours_per_week = hours_per_week
        service.status = "OPEN"
        update_fields = ["description", *request_fields, "skill", "hours_per_week", "status"]
        if has_custom_period:
            service.period_source = Service.SERVICE
            service.specific_start_date = start
            service.specific_end_date = end
        else:
            service.period_source = Service.ASSIGNMENT
            service.specific_start_date = None
            service.specific_end_date = None
        update_fields.extend(["period_source", "specific_start_date", "specific_end_date"])
        service.save(update_fields=update_fields)
    else:
        create_kwargs = {
            "assignment": assignment,
            "description": description,
            **request_fields,
            "skill": skill,
            "hours_per_week": hours_per_week,
            "status": "OPEN",
            "source": "wies",
        }
        if has_custom_period:
            create_kwargs["period_source"] = Service.SERVICE
            create_kwargs["specific_start_date"] = start
            create_kwargs["specific_end_date"] = end
        service = Service.objects.create(**create_kwargs)

    _apply_placement(
        assignment, service, placement_public_id, colleague, has_custom_period=has_custom_period, start=start, end=end
    )
    return service


def _apply_placement(
    assignment: Assignment,
    service: Service,
    placement_public_id: str | None,
    colleague: Colleague | None,
    *,
    has_custom_period: bool,
    start: date | None,
    end: date | None,
) -> None:
    """Creates, updates or deletes ``service``'s Placement from a validated row."""
    if placement_public_id:
        placement = Placement.objects.filter(public_id=placement_public_id, service__assignment=assignment).first()
        if placement is None:
            msg = "Een of meer plaatsingen bestaan niet meer. Herlaad de pagina en probeer opnieuw."
            raise ValidationError(msg)
        if placement.service_id != service.id:
            # The placement exists on this assignment but belongs to a
            # different service — only reachable via tampering.
            msg = "Een plaatsing verwijst naar een andere dienst. Herlaad de pagina en probeer opnieuw."
            raise ValidationError(msg)
        if colleague:
            update_fields = []
            if placement.colleague_id != colleague.id:
                placement.colleague_id = colleague.id
                update_fields.append("colleague_id")

            if has_custom_period:
                new_source = Placement.PLACEMENT
                new_start = start
                new_end = end
            else:
                new_source = Placement.SERVICE
                new_start = None
                new_end = None

            if placement.period_source != new_source:
                placement.period_source = new_source
                update_fields.append("period_source")
            if placement.specific_start_date != new_start:
                placement.specific_start_date = new_start
                update_fields.append("specific_start_date")
            if placement.specific_end_date != new_end:
                placement.specific_end_date = new_end
                update_fields.append("specific_end_date")

            if update_fields:
                placement.save(update_fields=update_fields)
        else:
            placement.delete()
    elif colleague:
        create_kwargs = {
            "colleague_id": colleague.id,
            "service": service,
            "source": "wies",
        }
        if has_custom_period:
            create_kwargs["period_source"] = Placement.PLACEMENT
            create_kwargs["specific_start_date"] = start
            create_kwargs["specific_end_date"] = end
        Placement.objects.create(**create_kwargs)


@transaction.atomic
def create_assignment_from_form(
    *,
    name: str,
    extra_info: str = "",
    start_date: date | None = None,
    end_date: date | None = None,
    owner: Colleague | None = None,
    primary_organization_id: int | None = None,
    involved_organization_ids: list[int] | None = None,
) -> Assignment:
    """Creates an Assignment with its organization links.

    Services and roles are added afterwards, one at a time, via the assignment
    panel (``save_service_from_form``), so none are created here.
    """
    assignment = Assignment.objects.create(
        name=name,
        start_date=start_date,
        end_date=end_date,
        extra_info=extra_info,
        owner=owner,
        source="wies",
    )

    if primary_organization_id:
        AssignmentOrganizationUnit.objects.create(
            assignment=assignment,
            organization_id=primary_organization_id,
            role="PRIMARY",
        )

    for org_id in involved_organization_ids or []:
        AssignmentOrganizationUnit.objects.create(
            assignment=assignment,
            organization_id=org_id,
            role="INVOLVED",
        )

    return assignment


def assignment_create_specs():
    """Returns the create-form specs: the same fields as the edit sheet, but
    without an object and without a per-object permission check — creating is
    gated on ``core.add_assignment``.
    """
    specs = [
        AssignmentEditables.name,
        AssignmentEditables.extra_info,
        AssignmentEditables.organizations,
        AssignmentEditables.period,
        AssignmentEditables.owner,
    ]
    return [(AssignmentEditables, spec, None) for spec in specs]


def create_assignment_from_specs(cleaned_data: dict) -> Assignment:
    """Creates an Assignment from the combined assignment form's cleaned_data.

    Services and roles are added afterwards via the assignment panel, so no
    services_data is passed here.
    """
    orgs = cleaned_data.get("organizations") or []
    primary_org = next((o["organization"] for o in orgs if o["role"] == "PRIMARY"), None)
    involved_orgs = [o["organization"] for o in orgs if o["role"] == "INVOLVED"]
    return create_assignment_from_form(
        name=cleaned_data["name"],
        extra_info=cleaned_data.get("extra_info", ""),
        start_date=cleaned_data.get("start_date"),
        end_date=cleaned_data.get("end_date"),
        owner=cleaned_data.get("owner"),
        primary_organization_id=primary_org.id if primary_org else None,
        involved_organization_ids=[o.id for o in involved_orgs],
    )


def find_duplicate_groups():
    """Finds assignments that share the same name, owner and primary organization."""
    qs = (
        Assignment.objects.filter(
            organization_relations__role="PRIMARY",
        )
        .values(
            "name",
            "owner",
            "organization_relations__organization",
        )
        .annotate(
            count=Count("id"),
        )
        .filter(
            count__gt=1,
        )
        .order_by("name")
    )

    groups = []
    for dupe in qs:
        assignments = (
            Assignment.objects.filter(
                name=dupe["name"],
                owner=dupe["owner"],
                organization_relations__role="PRIMARY",
                organization_relations__organization=dupe["organization_relations__organization"],
            )
            .select_related("owner")
            .prefetch_related(
                "services__placements__colleague",
                "services__skill",
                "organization_relations__organization",
            )
            .order_by("id")
        )
        group = list(assignments)
        # Avoid adding the same group twice (can happen with multiple orgs).
        if group and not any(g[0].id == group[0].id for g in groups):
            groups.append(group)
    return groups


@transaction.atomic
def merge_group(assignments):
    """Merges duplicate assignments into the first (lowest-id) one.

    Services and their placements move to the target with explicit dates pinned,
    the target's period widens to cover all of them, and the emptied duplicates
    are deleted.
    """
    target = assignments[0]
    duplicates = assignments[1:]

    all_starts = [a.start_date for a in assignments if a.start_date]
    all_ends = [a.end_date for a in assignments if a.end_date]
    new_start = min(all_starts) if all_starts else None
    new_end = max(all_ends) if all_ends else None

    if new_start != target.start_date or new_end != target.end_date:
        target.start_date = new_start
        target.end_date = new_end
        target.save(update_fields=["start_date", "end_date"])

    for dupe in duplicates:
        for svc in dupe.services.all():
            start, end = svc.start_date, svc.end_date
            svc.period_source = "SERVICE"
            svc.specific_start_date = start
            svc.specific_end_date = end
            svc.assignment = target
            svc.save(
                update_fields=[
                    "assignment",
                    "period_source",
                    "specific_start_date",
                    "specific_end_date",
                ]
            )

        dupe.organization_relations.all().delete()
        dupe.delete()


@contextmanager
def member_audit_event(request, assignment):
    """Wraps a single-service mutation, emitting one team-audit event around it.

    The mutation (e.g. ``save_service_from_form`` or ``service.delete()``) is
    written plainly inside the ``with`` block. The before/after snapshot stays
    whole-team, so the audit delta still reports exactly the one row that
    changed, keyed on the internal ``service.id``.
    """
    spec = AssignmentEditables.services
    before = spec.audit_state(assignment) if spec.audit_state else None
    with transaction.atomic():
        yield
        after = spec.audit_state(assignment) if spec.audit_state else None
        emit_inline_edit_audit_event(
            AssignmentEditables, spec, assignment, before, after, request.user, request=request
        )


def assignment_edit_specs(assignment, user, only=None):
    """Returns the combined assignment form's specs, filtered by permission.

    ``only`` (a spec name) narrows it to one field: a row's ⋯-menu edits just that
    field, while the pencil edits everything.
    """
    candidates = [
        AssignmentEditables.name,
        AssignmentEditables.extra_info,
        AssignmentEditables.organizations,
        AssignmentEditables.period,
        AssignmentEditables.owner,
    ]
    if only is not None:
        candidates = [spec for spec in candidates if spec.name == only]
    return [
        (AssignmentEditables, spec, assignment)
        for spec in candidates
        if has_permission(Verb.UPDATE, assignment, user, spec)
    ]


def external_source(assignment: Assignment) -> str:
    """The system that manages ``assignment`` ("OTYS"), or "" for Wies."""
    return assignment.get_source_display() if assignment.source not in ("wies", "") else ""


def active_assignments_for(colleague: Colleague) -> list[dict]:
    """The assignments ``colleague`` is placed on now or later, each with the
    services they fill there: ``[{"assignment": …, "services": […]}]``."""
    today = timezone.now().date()
    placements = annotate_placement_dates(
        Placement.objects.filter(colleague=colleague).select_related("service__assignment", "service__skill")
    )
    by_assignment: dict[int, dict] = {}
    for placement in placements:
        end_date = placement.actual_end_date
        if end_date is not None and today > end_date:
            continue
        assignment = placement.service.assignment
        entry = by_assignment.setdefault(assignment.id, {"assignment": assignment, "services": []})
        if placement.service not in entry["services"]:
            entry["services"].append(placement.service)
    return list(by_assignment.values())


def assignment_owner_mailto(assignment: Assignment) -> str:
    """A mailto (address and subject, no body) for the BM of ``assignment``, or ""."""
    if not assignment.owner or not assignment.owner.email:
        return ""
    subject = urllib.parse.quote(f"Opdracht {assignment.name}")
    return f"mailto:{assignment.owner.email}?subject={subject}"


ONBOARDING_SERVICE_SPECS = (ServiceEditables.skill, ServiceEditables.description, ServiceEditables.hours_per_week)


def onboarding_edit_specs(entry: dict, user) -> tuple[list, list[tuple[Service, list]]]:
    """What the onboarding edit screen lets ``user`` change on one entry.

    Returns the assignment's specs and, per service, that role's specs; a service
    with nothing editable is left out. The Business Manager is deliberately
    excluded: here they are the contact person, not something you set yourself.
    """
    assignment = entry["assignment"]
    assignment_specs = [
        triple for triple in assignment_edit_specs(assignment, user) if triple[1] is not AssignmentEditables.owner
    ]
    service_specs = []
    for service in entry["services"]:
        specs = [
            (ServiceEditables, spec, service)
            for spec in ONBOARDING_SERVICE_SPECS
            if has_permission(Verb.UPDATE, service, user, spec)
        ]
        if specs:
            service_specs.append((service, specs))
    return assignment_specs, service_specs


def onboarding_assignments(colleague: Colleague | None, user=None) -> list[dict]:
    """The entries for the onboarding self-check: each active assignment with its
    services, a mailto for its BM, and whether the edit screen has anything for
    ``user`` (which decides the "Wijzigen" button)."""
    if colleague is None:
        return []
    entries = active_assignments_for(colleague)
    for entry in entries:
        entry["owner_mailto"] = assignment_owner_mailto(entry["assignment"])
        entry["user_can_edit"] = False
        if user is not None:
            assignment_specs, service_specs = onboarding_edit_specs(entry, user)
            entry["user_can_edit"] = bool(assignment_specs or service_specs)
    return entries


def assignment_audit_snapshot(assignment) -> dict:
    """Snapshot for the create/delete audit event: every rol with who fills it
    (``"Java (Robbert)"``) or ``"open"``, plus the opdrachtgevers and the name.
    One entry per rol, so placements aren't duplicated."""
    services = []
    for s in assignment.services.select_related("skill").prefetch_related("placements__colleague"):
        rol = s.skill.name if s.skill_id else s.description
        names = [p.colleague.name for p in s.placements.all()]
        services.append(f"{rol} ({', '.join(names) if names else 'open'})")
    organizations = [rel.organization.label or rel.organization.name for rel in assignment.organization_relations.all()]
    snapshot = {"name": assignment.name}
    if services:
        snapshot["services"] = services
    if organizations:
        snapshot["organizations"] = organizations
    return snapshot


# The colleagues OTYS manages: their placements come in with the OTYS import.
OTYS_SUBORGANIZATIONS = ("Rijks ICT Gilde", "I-Interim Rijk", "Rijksconsultants", "Rijks I-Traineeship")


@dataclass
class ClearedAssignment:
    name: str
    colleagues: list[str]
    deleted: bool


@dataclass
class PlacementCleanup:
    assignments: list[ClearedAssignment] = field(default_factory=list)
    placements_deleted: int = 0
    services_deleted: int = 0
    assignments_deleted: int = 0


def remove_suborganization_placements(
    suborganization_names, *, apply: bool, user=None, request=None
) -> PlacementCleanup:
    """Removes the Wies placements of colleagues in these suborganizations.

    A Wies role left without anyone goes too, and so does a Wies opdracht left
    without roles; a role that was open before is an aanvraag and stays. Without
    ``apply`` everything runs and is rolled back, so the report is exact.
    Without ``user`` (the management command) the events have source "system".
    An unknown suborganization name raises SuborganizationNotFoundError.
    """
    suborganizations = [get_suborganization_by_name(name) for name in suborganization_names]
    placements = (
        Placement.objects.filter(source="wies", colleague__suborganization__in=suborganizations)
        .select_related("colleague", "service__assignment")
        .order_by("service__assignment__name", "colleague__name")
    )
    by_assignment = defaultdict(list)
    for placement in placements:
        by_assignment[placement.service.assignment].append(placement)

    cleanup = PlacementCleanup()
    with transaction.atomic():
        for assignment, removed in by_assignment.items():
            cleanup.assignments.append(_remove_placements(assignment, removed, cleanup, user, request))
        if not apply:
            transaction.set_rollback(True)
    return cleanup


def _remove_placements(assignment, placements, cleanup: PlacementCleanup, user, request) -> ClearedAssignment:
    source = "user" if user else "system"
    spec = AssignmentEditables.services
    before = spec.audit_state(assignment)
    snapshot = assignment_audit_snapshot(assignment)
    services = {placement.service for placement in placements}

    Placement.objects.filter(pk__in=[p.pk for p in placements]).delete()
    cleanup.placements_deleted += len(placements)
    emptied = [s.pk for s in services if s.source == "wies" and not s.placements.exists()]
    Service.objects.filter(pk__in=emptied).delete()
    cleanup.services_deleted += len(emptied)

    cleared = ClearedAssignment(
        name=assignment.name,
        colleagues=[p.colleague.name for p in placements],
        deleted=assignment.source == "wies" and not assignment.services.exists(),
    )
    if cleared.deleted:
        assignment_pk = assignment.pk
        assignment.delete()
        cleanup.assignments_deleted += 1
        create_event(
            object_type="Assignment",
            action="delete",
            source=source,
            object_id=assignment_pk,
            user=user,
            request=request,
            context=snapshot,
        )
    else:
        emit_inline_edit_audit_event(
            AssignmentEditables,
            spec,
            assignment,
            before,
            spec.audit_state(assignment),
            user,
            request=request,
            source=source,
        )
    return cleared
