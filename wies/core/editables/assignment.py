"""Editables for Assignment. Reused by the inline-edit view and the assignment-create sheet.

Permissions live in ``wies/core/permissions.py``.
"""

import urllib.parse
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import Http404
from django.urls import reverse
from django.utils import timezone

from wies.core.editables.service import ServiceEditables
from wies.core.fields import OrganizationsField
from wies.core.inline_edit import Editable, EditableCollection, EditableGroup, EditableSet
from wies.core.models import Assignment, AssignmentOrganizationUnit, Colleague, Placement, Skill
from wies.core.permission_engine import Verb, has_permission
from wies.core.roles import ROLE_BUSINESS_MANAGER, can_view_role_hours, is_business_manager_request
from wies.core.services.dates import request_period_text
from wies.core.services.markdown import markdown_text
from wies.core.services.urls import current_page_path, site_url
from wies.core.visibility_rules import LABELS, evaluate_placement_visibility
from wies.core.widgets import MARKDOWN_ERROR_MESSAGES, ComboBoxSelect, MarkdownEditorWidget


def _business_manager_queryset(assignment=None):
    # A callable so `choices` evaluates lazily per request.
    #
    # The current owner is always included, even outside the Business Manager
    # group: without a matching option the combo box renders empty and saving
    # clears the Business Manager. Owners are usually in that group, but the odd
    # one isn't.
    in_group = Q(user__groups__name=ROLE_BUSINESS_MANAGER)
    owner_id = getattr(assignment, "owner_id", None)
    if owner_id is not None:
        in_group |= Q(pk=owner_id)
    return Colleague.objects.filter(in_group).distinct().order_by("name")


def owner_display_context(assignment, request) -> dict:
    """Builds the link and mailto for the owner display partial.

    Derived only from ``assignment`` and ``request``, never the current page's GET
    params, so both survive an inline-edit/cancel re-render on ``/inline-edit/``
    (#395).
    """
    if not assignment.owner:
        return {"owner_url": "", "owner_mailto": ""}

    base_url = current_page_path(request)
    owner_url = f"{base_url}?collega={assignment.owner.public_id}"

    owner_mailto = ""
    if assignment.owner.email:
        opdracht_url = site_url(reverse("assignment-list") + f"?opdracht={assignment.public_id}", request)
        subject = urllib.parse.quote(f"Informatieverzoek over opdracht {assignment.name}")
        body_lines = [
            f"Beste {assignment.owner.name},",
            "",
            f"Ik zag deze opdracht {opdracht_url} op Wies."
            + (f" De beschrijving is: {assignment.extra_info}" if assignment.extra_info else ""),
            "",
            "Kun je me hier meer informatie over geven?",
        ]
        consultant_name = getattr(getattr(request.user, "colleague", None), "name", "")
        body_lines += ["", "Met vriendelijke groet,", "", consultant_name]
        body = urllib.parse.quote("\n".join(body_lines))
        owner_mailto = f"mailto:{assignment.owner.email}?subject={subject}&body={body}"

    return {"owner_url": owner_url, "owner_mailto": owner_mailto}


def sort_organization_rows(rows):
    """Primary first, then by name. In Python, not the database: the CSV import
    compares its own rows against ``organizations_initial``, and the database
    collation orders accents and case differently."""
    return sorted(rows, key=lambda row: (row["role"] != "PRIMARY", row["organization"].name))


def organizations_initial(assignment):
    return sort_organization_rows(
        {"organization": rel.organization, "role": rel.role}
        for rel in assignment.organization_relations.select_related("organization__parent__parent__parent__parent")
    )


def _save_organizations(assignment, value):
    # Atomic so a partial failure rolls back, preserving the existing selection.
    with transaction.atomic():
        AssignmentOrganizationUnit.objects.filter(assignment=assignment).delete()
        for row in value:
            AssignmentOrganizationUnit.objects.create(
                assignment=assignment,
                organization=row["organization"],
                role=row["role"],
            )


def _organizations_audit_state(value) -> list[dict]:
    if not value:
        return []
    return [{"name": (row["organization"].label or row["organization"].name), "role": row["role"]} for row in value]


def _organizations_render_change(state) -> str:
    if not state:
        return "geen"
    parts = []
    for row in state:
        if row["role"] == "PRIMARY":
            parts.append(f"{row['name']} (primair)")
        else:
            parts.append(row["name"])
    return ", ".join(parts)


def skill_choices():
    choices = [("", " "), ("__new__", "+ Nieuwe rol")]
    choices.extend((str(s.public_id), s.name) for s in Skill.objects.order_by("name"))
    return choices


def _services_initial(assignment):
    """Returns one row per service, vacancies first."""
    # One prefetch for the latest placement per service, instead of a query each.
    services = (
        assignment.services.select_related("skill")
        .prefetch_related(
            Prefetch(
                "placements",
                # service__assignment keeps placement.start_date/end_date, which
                # resolve through service → assignment, from querying per row.
                queryset=Placement.objects.select_related("colleague__suborganization", "service__assignment").order_by(
                    "-id"
                ),
                to_attr="ordered_placements",
            )
        )
        .order_by("id")
    )

    rows = []
    for service in services:
        placement = service.ordered_placements[0] if service.ordered_placements else None
        effective_start = placement.start_date if placement else service.start_date
        effective_end = placement.end_date if placement else service.end_date
        # Compared on the effective period rather than placement.period_source,
        # which lies for a placement inheriting from a service with pinned dates.
        # "Per direct" or a duration is a period of its own, even when the
        # dates it leaves empty happen to match an opdracht without dates.
        inherits_assignment_period = (
            effective_start == assignment.start_date
            and effective_end == assignment.end_date
            and not service.starts_immediately
            and not service.duration_months
        )
        rows.append(
            {
                # public_id strings: these identify the row across the client
                # boundary (panel URLs, the hidden form inputs, the ?bewerken=
                # resolver). The integer PK never leaves the server; the audit
                # snapshot re-derives it from ``service`` below.
                "service_public_id": str(service.public_id),
                "assignment_public_id": str(assignment.public_id),
                "placement_public_id": str(placement.public_id) if placement else None,
                "skill": str(service.skill.public_id) if service.skill_id else "",
                "skill_name": service.skill.name if service.skill else "",
                "description": service.description,
                "request_description": service.request_description,
                "location": service.location,
                "starts_immediately": service.starts_immediately,
                "duration_months": service.duration_months,
                "hours_per_week": service.hours_per_week,
                "is_filled": "ingevuld" if placement is not None else "aanvraag",
                "colleague": placement.colleague if placement else None,
                "has_custom_period": inherits_assignment_period,
                "placement_start_date": effective_start,
                "placement_end_date": effective_end,
                "placement": placement,
                "service": service,
                # A member OTYS keeps on a Wies opdracht: read-only among editable
                # ones. On an OTYS opdracht the whole team is, and says so once.
                "external_source": (
                    service.get_source_display() if assignment.is_wies_sourced and not service.is_wies_sourced else ""
                ),
            }
        )
    rows.sort(key=lambda r: r["is_filled"])
    return rows


def visible_service_rows(assignment, request) -> list[dict]:
    """Returns viewer-filtered team rows for display.

    ``_services_initial`` returns every placement; here a placement that is not
    currently active is hidden from unrelated viewers — only the placed colleague
    and Business Managers see it, flagged ``historical`` with a label and privacy
    note.

    ``can_edit_role`` marks a row whose Taken the viewer keeps without editing the
    team member: their own, or any on an OTYS opdracht they are Business Manager of
    ("Taken wijzigen" in the row menu). The hours are not theirs to keep: those
    follow the assignment's edit rights, like the role itself.

    ``show_hours`` gates the hours of a placed row (``can_view_role_hours``); an
    aanvraag row shows them to everyone. ``shown_hours`` is the outcome.
    ``period_text`` is an aanvraag row's period in words.

    ``panel_url`` is where the row leads: a placed row to the colleague panel
    with this opdracht unfolded, an aanvraag row to its own panel. ``edit_url``
    opens the row's sheet: the member sheet for a team editor, the Taken sheet
    for the placed viewer.
    """
    today = timezone.now().date()
    viewer = getattr(request.user, "colleague", None)

    visible = []
    for row in _services_initial(assignment):
        row["edit_url"] = _panel_query(opdracht=row["assignment_public_id"], bewerken=row["service_public_id"])
        placement = row["placement"]
        if placement is None:  # vacancy → visible to everyone
            row["panel_url"] = _panel_query(aanvraag=row["service_public_id"])
            row["shown_hours"] = row["hours_per_week"]
            row["period_text"] = request_period_text(row["service"])
            visible.append(row)
            continue
        row["panel_url"] = _panel_query(collega=placement.colleague.public_id, uitgeklapt=row["assignment_public_id"])
        # Only the viewer's own rows and their own opdracht qualify, so the rule
        # (a query) runs for those and not for every member of every team.
        row["can_edit_role"] = (
            viewer is not None
            and viewer.id in (placement.colleague_id, assignment.owner_id)
            and has_permission(Verb.UPDATE, row["service"], request.user, ServiceEditables.description)
        )
        row["show_hours"] = can_view_role_hours(request.user, placement)
        row["shown_hours"] = row["hours_per_week"] if row["show_hours"] else None
        result = evaluate_placement_visibility(
            row["placement_start_date"],
            row["placement_end_date"],
            placement.colleague_id,
            request,
            today,
        )
        if not result.visible:
            continue
        if result.timing == "active":
            visible.append(row)
        else:
            visible.append(
                {
                    **row,
                    "historical": True,
                    "period_label": LABELS.get(result.timing),
                    "privacy_warning_text": result.privacy_note,
                }
            )
    return visible


def _panel_query(**params) -> str:
    return "?" + urllib.parse.urlencode(params)


def visible_service_or_404(assignment, request, service_public_id):
    """Resolves a team row through the viewer's filtered rows, so a hidden row
    is as unreachable for a mutation as it is for the sheet.

    The GET sheet resolves ``?bewerken=`` against ``visible_service_rows``; the
    edit/delete endpoints mutate the same row and must apply the same visibility
    gate, not just the UPDATE-permission gate (#655).
    """
    row = next(
        (r for r in visible_service_rows(assignment, request) if r["service_public_id"] == str(service_public_id)),
        None,
    )
    if row is None:
        msg = "Unknown service"
        raise Http404(msg)
    return row["service"]


def _services_display_context(assignment, request) -> dict:
    return {"value": visible_service_rows(assignment, request)}


def _fmt_date(value) -> str | None:
    """Returns an ISO string, since dates are not JSON-serialisable in audit state."""
    return value.isoformat() if value else None


def _service_audit_row(row: dict) -> dict:
    return {
        "id": row["id"],
        "skill_name": row["skill_name"],
        "colleague_name": row["colleague"].name if row["colleague"] else None,
        # The name is for display only; visibility is decided on the id, since a
        # name can change and two colleagues can share one (#551).
        "colleague_id": row["colleague"].id if row["colleague"] else None,
        "description": row["description"] or "",
        # No request_description: a vacancy text is too long to quote in the
        # timeline's running sentence, so like the hours it leaves no entry.
        # No hours_per_week: no history is kept of a role's hours (agreed with
        # Patrick, 13 July 2026), so an hours-only edit leaves no timeline entry.
        # Included so a period-only edit registers as a change (#393).
        "has_custom_period": row["has_custom_period"],
        "start_date": _fmt_date(row["placement_start_date"]),
        "end_date": _fmt_date(row["placement_end_date"]),
    }


def _services_audit_state(assignment) -> list[dict]:
    # The audit snapshot keys on the integer PK; _services_initial rows now carry
    # only the public_id, so re-derive the PK from the row's service instance.
    return [_service_audit_row({**row, "id": row["service"].id}) for row in _services_initial(assignment)]


def placement_audit_row(placement) -> dict:
    """Returns an audit row for one placement, shaped like a services-collection row.

    Lets a period edit made directly on a placement show on the assignment
    timeline, not only via "Team bewerken" (#393).
    """
    service = placement.service
    return _service_audit_row(
        {
            "id": service.id,
            "skill_name": service.skill.name if service.skill else "",
            "colleague": placement.colleague,
            "description": service.description,
            "has_custom_period": placement.period_source != Placement.PLACEMENT,
            "placement_start_date": placement.start_date,
            "placement_end_date": placement.end_date,
        }
    )


def _service_row_label(row: dict) -> str:
    skill = row.get("skill_name") or "?"
    name = row.get("colleague_name")
    return f"{skill} ({name if name else 'open'})"


def _period_label(row: dict) -> str:
    start = _date_nl(row.get("start_date"))
    end = _date_nl(row.get("end_date"))
    period = f"{start or '?'} t/m {end or '?'}"
    # `has_custom_period` is inverted: truthy means inherited, not custom. The
    # dates show either way so the old period stays visible (#393).
    if row.get("has_custom_period"):
        return f"{period} (volgt opdracht)"
    return period


def _date_nl(iso: str | None) -> str | None:
    """Converts ISO yyyy-mm-dd to Dutch dd-mm-yyyy for timeline display."""
    if not iso:
        return None
    y, m, d = iso.split("-")
    return f"{d}-{m}-{y}"


def _change_colleague_ids(change: dict) -> set[int | None]:
    """Returns the ids of the colleagues a team change names.

    A row written before the snapshot froze the id names someone it cannot
    identify. That comes back as ``None``, which is no colleague's id, so such a
    row is cleared for nobody instead of being matched on its name (#551).
    """
    ids = set()
    for side in ("old", "new"):
        row = change.get(side)
        if row and row.get("colleague_name"):
            ids.add(row.get("colleague_id"))
    return ids


def _visible_colleague_ids(assignment, request, viewer) -> set[int]:
    """Returns the ids of the colleagues ``viewer`` may already see on this assignment.

    Cached on the request, keyed by assignment: the timeline calls this once per
    team event and ``visible_service_rows`` costs a query each time. The request
    is the cache key because the answer depends on the viewer, and a request has
    exactly one.
    """
    if not hasattr(request, "wies_visible_colleague_ids"):
        request.wies_visible_colleague_ids = {}
    cache = request.wies_visible_colleague_ids
    if assignment.id not in cache:
        ids = {row["colleague"].id for row in visible_service_rows(assignment, request) if row["colleague"]}
        if viewer is not None:
            ids.add(viewer.id)
        cache[assignment.id] = ids
    return cache[assignment.id]


def restricted_change_ids(assignment, changes: list[dict]) -> set[int | None]:
    """Returns the colleagues these team rows mention that not everyone sees.

    Drives the note on a timeline row: a viewer who gets a change naming someone
    outside the public row set (a Business Manager, or the person themselves)
    should know the row is hidden from others. Tested against what an outsider
    would see, not against the viewer's own rights, since their own id would
    otherwise always make the row look visible. Holds ``None`` for a row that
    names someone it cannot identify (see ``_change_colleague_ids``).
    """
    if not changes:
        return set()
    # visible_service_rows only reads request.user, so a bare object without one
    # yields the rows as an outsider sees them.
    public_rows = visible_service_rows(assignment, SimpleNamespace(user=None))
    public_ids = {row["colleague"].id for row in public_rows if row["colleague"]}
    return {colleague_id for change in changes for colleague_id in _change_colleague_ids(change)} - public_ids


def _services_visible_changes(assignment, request, changes: list[dict]) -> list[dict]:
    """Returns viewer-filtered team changes for the audit timeline.

    Mirrors ``visible_service_rows``: a change survives only if every colleague
    it mentions is one the viewer may already see, so vacancies always survive.
    Matched on the colleague rather than the row id, because the snapshot is
    frozen and a since-removed or re-filled row would leak the earlier name. And
    on the colleague's id rather than their name, which can change and need not
    be unique (#551).
    Changes are dropped whole rather than redacted, so the timeline cannot betray
    that a hidden placement exists.
    """
    viewer = getattr(getattr(request, "user", None), "colleague", None)
    if is_business_manager_request(request):
        return changes
    allowed = _visible_colleague_ids(assignment, request, viewer)
    return [change for change in changes if _change_colleague_ids(change) <= allowed]


def _services_render_change(change: dict) -> dict:
    """Returns one clause per change, phrased to slot into the timeline's running
    sentence ("<auteur> heeft <clause>, <clause> en <clause>.").
    """
    old, new = change.get("old"), change.get("new")
    if old is None:
        return {"text": f"{_service_row_label(new)} toegevoegd"}
    if new is None:
        return {"text": f"{_service_row_label(old)} verwijderd"}
    old_label = _service_row_label(old)
    new_label = _service_row_label(new)
    if old_label != new_label:
        return {"text": f"{old_label} naar {new_label} gewijzigd"}
    old_period = _period_label(old)
    new_period = _period_label(new)
    if old_period != new_period:
        return {"text": f"de periode van {new_label} van {old_period} naar {new_period} gewijzigd"}
    # The quote runs inside a sentence, so the Markdown markers stay out of it.
    old_desc = markdown_text(old.get("description"))
    new_desc = markdown_text(new.get("description"))
    if not old_desc:
        return {"text": f'de toelichting "{new_desc}" voor {new_label} toegevoegd'}
    if not new_desc:
        return {"text": f'de toelichting "{old_desc}" voor {new_label} verwijderd'}
    return {"text": f'de toelichting voor {new_label} van "{old_desc}" naar "{new_desc}" gewijzigd'}


def _validate_period(cleaned):
    """Rejects an end date before the start date, across the period group."""
    start, end = cleaned.get("start_date"), cleaned.get("end_date")
    if start and end and end < start:
        raise ValidationError({"end_date": "Einddatum moet na startdatum liggen."})
    return cleaned


def _save_period(assignment, cleaned):
    """Saves the assignment period."""
    assignment.start_date = cleaned.get("start_date")
    assignment.end_date = cleaned.get("end_date")
    assignment.save(update_fields=["start_date", "end_date"])


class AssignmentEditables(EditableSet):
    class Meta:
        model = Assignment

    audit_events = True

    name = Editable(
        label="Opdrachtnaam",
        error_messages={"required": "Opdrachtnaam is verplicht"},
    )

    extra_info = Editable(
        label="Opdrachtomschrijving",
        help_text="Waar gaat de opdracht over?",
        widget=MarkdownEditorWidget(attrs={"rows": 4}),
        error_messages=MARKDOWN_ERROR_MESSAGES,
        display="forms/displays/textarea.html",
    )

    start_date = Editable(label="Startdatum")

    end_date = Editable(label="Einddatum")

    owner = Editable(
        label="Business Manager",
        choices=_business_manager_queryset,
        widget=ComboBoxSelect,
        required=True,
        empty_label=" ",
        error_messages={"required": "Selecteer een business manager."},
        audit_state=lambda c: c.name if c else None,
        display="forms/displays/assignment_owner.html",
        display_context=owner_display_context,
    )

    period = EditableGroup(
        label="Opdrachtperiode",
        fields=[start_date, end_date],
        clean=_validate_period,
        save=_save_period,
        display="forms/displays/assignment_period.html",
    )

    organizations = Editable(
        label="Opdrachtgever(s)",
        help_text="Minimaal 1 opdrachtgever.",
        form_field_factory=lambda: OrganizationsField(required=True),
        initial=organizations_initial,
        save=_save_organizations,
        audit_state=_organizations_audit_state,
        render_change=_organizations_render_change,
        display="forms/displays/organizations.html",
    )

    # Read-only collection: the team is not edited in place. The per-member sheet
    # (assignment_member_edit_view) builds a single-row `ServiceForm` directly and
    # audits via member_audit_event, so the audit hooks below still apply.
    services = EditableCollection(
        label="Team",
        initial=_services_initial,
        audit_state=_services_audit_state,
        render_change=_services_render_change,
        visible_changes=_services_visible_changes,
        hide_edit_button=True,
        display="forms/displays/assignment_services.html",
        display_context=_services_display_context,
    )
