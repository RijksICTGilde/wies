"""Side-panel data for an opdracht, collega and aanvraag, shared by the list pages."""

from django.core.exceptions import ValidationError
from django.http import Http404
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone

from wies.core.editables.assignment import (
    AssignmentEditables,
    organizations_initial,
    owner_display_context,
    skill_choices,
    visible_service_rows,
)
from wies.core.editables.service import ServiceEditables
from wies.core.forms import ServiceForm
from wies.core.inline_edit.display import spec_label
from wies.core.inline_edit.forms import (
    build_combined_form_class,
)
from wies.core.models import (
    DEFAULT_HOURS_PER_WEEK,
    Assignment,
    AssignmentOrganizationUnit,
    Colleague,
    Placement,
    Service,
)
from wies.core.permission_engine import Verb, has_permission, has_permission_regardless_of_source
from wies.core.querysets import (
    annotate_placement_dates,
    label_categories_for_everyone,
)
from wies.core.roles import (
    can_view_role_hours,
)
from wies.core.services.aanvragen import (
    aanvraag_role,
    team_names_text,
)
from wies.core.services.assignments import (
    assignment_create_specs,
    assignment_edit_specs,
    external_source,
)
from wies.core.services.dates import request_period_text
from wies.core.services.markdown import is_long_text, join_plain, markdown_text
from wies.core.services.occupancy import (
    PHASE_BY_TIMING,
    placement_order_key,
)
from wies.core.services.placements import (
    placement_edit_specs,
)
from wies.core.services.urls import rebuild_url
from wies.core.visibility_rules import (
    LABELS,
    evaluate_assignment_visibility,
    evaluate_placement_visibility,
)

from ._common import build_close_url, build_panel_url, is_side_panel_request, resolve_panel_object


def build_assignment_panel_data(assignment, request):
    """Builds the assignment panel context, shared by both views."""
    team_rows = visible_service_rows(assignment, request)
    for row in team_rows:
        # The viewer's own row: its menu speaks of "mijn", not "teamlid".
        row["is_viewer"] = bool(row["colleague"]) and row["colleague"].user_id == request.user.id
    data = {
        "panel_content_template": "parts/assignment_panel_content.html",
        "panel_title": assignment.name,
        "close_url": build_close_url(request),
        "assignment": assignment,
        "team_rows": team_rows,
        # Same human label as the "Externe bron" row, so the intro says "OTYS",
        # not the raw key "otys_iir".
        "team_external_source": external_source(assignment),
        # A Wies opdracht with members the OTYS import keeps: each such row says so.
        "team_partly_external": assignment.is_wies_sourced and assignment.has_otys_services,
        "user_can_edit": bool(assignment_edit_specs(assignment, request.user)),
        "user_can_delete": has_permission(Verb.DELETE, assignment, request.user),
        "user_can_edit_team": has_permission(Verb.UPDATE, assignment, request.user, AssignmentEditables.services),
        # "Beheerd in OTYS" explains a missing pencil: said only to whoever would
        # otherwise have had one.
        "show_source_notes": has_permission_regardless_of_source(
            Verb.UPDATE, assignment, request.user, AssignmentEditables.services
        ),
        "show_updates_tab": assignment.source != "otys_iir",
        "organization_count": assignment.organization_relations.count(),
        # Read-only display context: per-field inline edit was replaced by the
        # edit child sheet, so the panel shows values directly.
        "organization_rows": organizations_initial(assignment),
        "owner_display": owner_display_context(assignment, request),
        "edit_panel_url": build_panel_url(request, opdracht=assignment.public_id, bewerken=1),
        "member_add_aanvraag_url": build_panel_url(request, opdracht=assignment.public_id, toevoegen="aanvraag"),
        "member_add_ingevuld_url": build_panel_url(request, opdracht=assignment.public_id, toevoegen="consultant"),
    }
    # Child sheets: ?bewerken=1 opens the combined assignment form,
    # ?bewerken=<service public_id> the sheet of that team member and
    # ?toevoegen= the form for a new one. Without the rights, or for a member
    # that is not in this opdracht's visible team, the panel stays read-only.
    bewerken = request.GET.get("bewerken", "")
    toevoegen = request.GET.get("toevoegen", "")
    if bewerken == "1":
        sheet = build_assignment_edit_panel_data(assignment, request)
    elif bewerken:
        row = _team_row(team_rows, bewerken)
        sheet = build_service_edit_sheet(row, request, back_text=assignment.name) if row else None
    elif toevoegen in _MEMBER_ADD_HEADINGS:
        sheet = build_assignment_member_panel_data(
            assignment,
            request,
            member_form=ServiceForm(initial=_new_member_initial(toevoegen), skill_choices=skill_choices()),
            member_heading=_MEMBER_ADD_HEADINGS[toevoegen],
        )
    else:
        sheet = None
    if sheet is not None:
        data.update(sheet)
    return data


# ?toevoegen= values and the heading of the sheet each opens.
_MEMBER_ADD_HEADINGS = {"aanvraag": "Aanvraag toevoegen", "consultant": "Geplaatste consultant toevoegen"}


def _new_member_initial(kind: str) -> dict:
    """The new row's initial values, with the status preselected."""
    return {
        "is_filled": "ingevuld" if kind == "consultant" else "aanvraag",
        "has_custom_period": True,
        "hours_per_week": DEFAULT_HOURS_PER_WEEK,
    }


def _team_row(team_rows, service_public_id: str):
    """The row of ``service_public_id`` among the viewer's visible team rows, or None.

    A malformed or foreign id just misses: the rows only hold this opdracht's
    visible members.
    """
    return next((r for r in team_rows if r["service_public_id"] == service_public_id), None)


def build_service_edit_sheet(row, request, *, back_text):
    """The edit sheet of one team row, for the panel the user is on.

    ``row`` comes from ``visible_service_rows``, so a hidden member never gets
    here. A team editor gets the member sheet; a placed consultant without
    that right the "Taken wijzigen" sheet of their own row; anyone else None,
    which leaves the host panel read-only. ``back_text`` names the host panel.
    The heading follows the row menu's item: a vacancy is an aanvraag.
    """
    # A member the OTYS import keeps gets no member sheet, even on a Wies opdracht.
    member_sheet = (
        build_assignment_member_panel_data(
            row["service"].assignment,
            request,
            member_form=ServiceForm(initial=row, skill_choices=skill_choices()),
            member_heading="Teamlid wijzigen" if row["placement"] else "Aanvraag wijzigen",
            back_text=back_text,
        )
        if row["service"].is_wies_sourced
        else None
    )
    if member_sheet is not None:
        return member_sheet
    if row.get("can_edit_role"):
        return build_placement_edit_panel_data(row["placement"], request, only="skill", back_text=back_text)
    return None


def build_assignment_create_panel_data(request, form, *, parent_url=None):
    """Builds panel_data for the empty or invalid create form.

    Shared by the list GET branch (``?nieuwe-opdracht``) and the POST handler.
    ``parent_url`` lets an invalid POST pass the sanitised ``terug_url`` back, so
    the return address survives a failed submit.
    """
    return {
        "form": form,
        "panel_content_template": "parts/assignment_create_panel_content.html",
        "edit_url": reverse("assignment-create-sheet"),  # POST target
        "parent_url": parent_url if parent_url is not None else build_close_url(request),
        "edit_heading": "Opdracht invoeren",
        "submit_label": "Voer opdracht in",
    }


def _merge_date_range(existing: dict, start, end):
    """Widen the date range of an assignment entry to include the given start/end."""
    if start and (existing["start_date"] is None or start < existing["start_date"]):
        existing["start_date"] = start
    if end and (existing["end_date"] is None or end > existing["end_date"]):
        existing["end_date"] = end


def _make_assignment_entry(name, aid, request, public_id=None, start_date=None, end_date=None, **extra):
    """Build a standard assignment dict for panel display."""
    return {
        "name": name,
        "id": aid,
        "public_id": public_id,
        "tags": {},
        "assignment_url": build_panel_url(request, opdracht=public_id),
        "start_date": start_date,
        "end_date": end_date,
        "historical": False,
        "privacy_warning_text": None,
        **extra,
    }


def get_colleague_assignments(request, colleague):
    today = timezone.now().date()

    active_by_id: dict[int, dict] = {}
    historical_by_id: dict[int, dict] = {}

    # --- Placements (both active and ended) ---
    placement_qs = (
        Placement.objects.filter(colleague=colleague)
        .select_related("service__assignment", "service__skill")
        .values(
            "id",
            "public_id",
            "service__assignment__id",
            "service__assignment__public_id",
            "service__assignment__name",
            "service__assignment__source",
            "service__assignment__start_date",
            "service__assignment__end_date",
            "service__skill__name",
            "service__public_id",
            "service__description",
            "service__hours_per_week",
        )
        .distinct()
    )
    placement_qs = annotate_placement_dates(placement_qs)
    # Every placement here is this colleague's, so the hours rule is one answer.
    show_hours = can_view_role_hours(request.user, Placement(colleague_id=colleague.id))
    # Likewise the right to edit the role text: it is the viewer's own row or it
    # is not, the same for every placement on this panel.
    viewer = getattr(request.user, "colleague", None)
    is_own_panel = viewer is not None and viewer.id == colleague.id

    # The pencil asks the rules, so it shows exactly when the sheet would open.
    own_services = (
        Service.objects.select_related("assignment")
        .filter(placements__colleague=colleague)
        .in_bulk(field_name="public_id")
        if is_own_panel
        else {}
    )
    for placement in placement_qs:
        assignment_id = placement["service__assignment__id"]
        start = placement.get("actual_start_date")
        end = placement.get("actual_end_date")
        # Active placements are public; ended or not-yet-started ones are only
        # visible to the placed colleague and the Business Managers.
        result = evaluate_placement_visibility(start, end, colleague.id, request, today)
        if not result.visible:
            continue

        bucket = active_by_id if result.timing == "active" else historical_by_id
        if assignment_id not in bucket:
            bucket[assignment_id] = _make_assignment_entry(
                placement["service__assignment__name"],
                assignment_id,
                request,
                start_date=start,
                end_date=end,
                historical=result.timing != "active",
                privacy_warning_text=result.privacy_note,
                period_label=LABELS.get(result.timing),
                public_id=placement["service__assignment__public_id"],
                phase=PHASE_BY_TIMING[result.timing],
            )
        else:
            _merge_date_range(bucket[assignment_id], start, end)
            # A planned and a finished placement share an entry; it sorts as planned.
            if result.timing == "future":
                bucket[assignment_id]["phase"] = PHASE_BY_TIMING["future"]
        # Per opdracht, not per panel: an externally sourced one is read-only
        # for everyone, so a pencil there would open nothing (#311).
        service = own_services.get(placement["service__public_id"])
        can_edit_own_role = service is not None and has_permission(
            Verb.UPDATE, service, request.user, ServiceEditables.description
        )
        edits_whole_team = can_edit_own_role and has_permission(Verb.UPDATE, service, request.user)
        skill_name = placement["service__skill__name"]
        if skill_name:
            # The open card shows the placement itself: its own dates, hours
            # (under the hours rule) and the role description.
            bucket[assignment_id]["tags"][skill_name] = {
                "description": placement["service__description"],
                "start": start,
                "end": end,
                "hours": placement["service__hours_per_week"] if show_hours else None,
                # The label names the sheet the right opens, not the pencil.
                # The sheet sits on this panel with the card unfolded, so back
                # and save return here.
                "edit_url": (
                    build_panel_url(
                        request,
                        collega=colleague.public_id,
                        uitgeklapt=placement["service__assignment__public_id"],
                        bewerken=placement["service__public_id"],
                    )
                    if can_edit_own_role
                    else None
                ),
                "edit_label": "Mijn rol wijzigen" if edits_whole_team else "Mijn taken wijzigen",
            }

    # BM roles (active and ended)
    bm_assignments = Assignment.objects.filter(owner=colleague).values_list(
        "id", "public_id", "name", "start_date", "end_date"
    )
    for assignment_id, public_id, name, start_date, end_date in bm_assignments:
        # Active and not-yet-started owned assignments are public; ended ones are
        # only shown to a privileged viewer (the Business Manager role).
        result = evaluate_assignment_visibility(start_date, end_date, request, today)

        existing = historical_by_id.get(assignment_id) or active_by_id.get(assignment_id)
        if existing is not None:
            existing["tags"]["Business Manager"] = None
            continue
        if not result.visible:
            continue

        if result.timing == "ended":
            historical_by_id[assignment_id] = _make_assignment_entry(
                name,
                assignment_id,
                request,
                public_id=public_id,
                start_date=start_date,
                end_date=end_date,
                tags={"Business Manager": None},
                historical=True,
                privacy_warning_text=result.privacy_note,
                period_label=LABELS["ended"],
                phase=PHASE_BY_TIMING[result.timing],
            )
        else:
            active_by_id[assignment_id] = _make_assignment_entry(
                name,
                assignment_id,
                request,
                public_id=public_id,
                start_date=start_date,
                end_date=end_date,
                tags={"Business Manager": None},
                phase=PHASE_BY_TIMING[result.timing],
            )

    # Batch-fetch primary organization names for all assignments
    all_ids = set(active_by_id) | set(historical_by_id)
    primary_orgs = dict(
        AssignmentOrganizationUnit.objects.filter(
            assignment_id__in=all_ids,
            role="PRIMARY",
        ).values_list("assignment_id", "organization__name")
    )

    # Convert tag sets to sorted lists for deterministic template rendering
    for assignment in (*active_by_id.values(), *historical_by_id.values()):
        assignment["tags"] = sorted(
            [{"skill": name, **(info or {})} for name, info in assignment["tags"].items()],
            key=lambda t: t["skill"],
        )
        assignment["organization"] = primary_orgs.get(assignment["id"])

    # The order of the bars on Bezetting, so the panel and the timeline agree.
    assignments = sorted(
        (*active_by_id.values(), *historical_by_id.values()),
        key=lambda a: placement_order_key(a["phase"], a["start_date"]),
    )

    # ?uitgeklapt= (the way in from a team row) opens that opdracht's Taken, so
    # the role you came from is in view at once. A single opdracht is always
    # open: collapsed, it reads as if the list itself were cut off.
    opened = request.GET.get("uitgeklapt", "")
    for entry in assignments:
        _add_cv_rows(entry, open_requested=len(assignments) == 1 or str(entry["public_id"]) == opened)
    return assignments


# Three clamped lines at roughly 90 characters on a wide panel. Past this the
# toggle is certain, also without JavaScript; below it cv_clamp.js shows the
# toggle when a narrow screen clamps a shorter text.
_CV_PREVIEW_CHARS = 240


_CV_ROLE_NAMES = 3


def _add_cv_rows(entry: dict, *, open_requested: bool) -> None:
    """Adds the Rol and Taken rows of a cv entry.

    A placement tag carries dates; the "Business Manager" tag does not: it is
    an ownership tag that shares the Rol line, and it has no Taken.
    """
    names = [tag["skill"] for tag in entry["tags"]]
    roles = [tag for tag in entry["tags"] if "start" in tag]
    more = len(names) - _CV_ROLE_NAMES
    entry["role_text"] = ", ".join(names[:_CV_ROLE_NAMES]) + (f" +{more} meer" if more > 0 else "")
    entry["role_hours"] = f"{roles[0]['hours']} uur per week" if len(roles) == 1 and roles[0]["hours"] else ""
    entry["taken"] = _cv_taken(roles, open_requested=open_requested) if roles else None


def _cv_taken(roles: list[dict], *, open_requested: bool) -> dict:
    """The Taken row: a preview, one block per role behind "Toon meer", and
    the viewer's own pencil.

    One role's preview is its formatted text, cut at five lines. Several
    roles run together as plain words, so a list or a second paragraph only
    shows in their blocks and needs "Toon meer" even when short.
    """
    described = [role for role in roles if role["description"]]
    preview = join_plain(markdown_text(role["description"]) for role in described)
    formatted = len(described) == 1
    if formatted:
        has_more = is_long_text(described[0]["description"])
    else:
        multiline = any("\n" in role["description"].strip() for role in described)
        has_more = len(preview) > _CV_PREVIEW_CHARS or multiline
    # The sheet is per role, so with several roles the pencil could not say which.
    own = roles[0] if len(roles) == 1 and roles[0]["edit_url"] else None
    return {
        "preview": preview,
        "formatted": formatted,
        "has_more": has_more,
        "open": has_more and open_requested,
        "blocks": [
            {"label": role["skill"] if len(roles) > 1 else None, "text": role["description"]} for role in described
        ],
        "edit_url": own["edit_url"] if own else None,
        "edit_label": own["edit_label"] if own else None,
    }


def build_colleague_panel_data(colleague, request):
    """Builds the colleague panel context, shared by both views."""
    assignments = get_colleague_assignments(request, colleague)
    data = {
        "panel_content_template": "parts/colleague_panel_content.html",
        "panel_title": colleague.name,
        "close_url": build_close_url(request),
        "colleague": colleague,
        "labels": list(colleague.labels.filter(category__in=label_categories_for_everyone())),
        "assignments": assignments,
    }
    # ?bewerken=<service public_id>: the sheet of one of this colleague's roles,
    # opened from the pencil on an opdracht card.
    bewerken = request.GET.get("bewerken", "")
    if bewerken:
        sheet = _colleague_role_sheet(colleague, request, bewerken)
        if sheet is not None:
            data.update(sheet)
    return data


def _colleague_role_sheet(colleague, request, service_public_id):
    """The edit sheet of the role ``service_public_id`` of ``colleague``, or None.

    Only a role this colleague is placed on, and only through the viewer's
    visible team rows, the same gate as on the opdracht panel.
    """
    try:
        service = (
            Service.objects.select_related("assignment")
            .filter(public_id=service_public_id, placements__colleague=colleague)
            .first()
        )
    except ValidationError, ValueError:
        return None
    if service is None:
        return None
    row = _team_row(visible_service_rows(service.assignment, request), service_public_id)
    if row is None or row["placement"] is None or row["placement"].colleague_id != colleague.id:
        return None
    return build_service_edit_sheet(row, request, back_text=colleague.name)


def resolve_aanvraag_panel(request, public_id):
    """Resolves ``?aanvraag=`` to an open role, through the viewer's own rows.

    Only a vacancy has this panel: a filled row's hours and role text follow
    the team-row rules this read view does not apply, so resolving one here
    would hand out what the team list withholds (#693). Same gate as
    ``visible_service_or_404`` uses for mutations (#655). Not-found, hidden and
    filled are indistinguishable.
    """
    service = resolve_panel_object(request, Service, public_id, select_related=("assignment", "skill"))
    if service is not None:
        row = next(
            (r for r in visible_service_rows(service.assignment, request) if r["service_public_id"] == str(public_id)),
            None,
        )
        if row is not None and row["placement"] is None:
            return service
    if is_side_panel_request(request):
        raise Http404 from None
    return None


def build_aanvraag_panel_data(service, request):
    """Builds the aanvraag panel: the read view of one open role on an opdracht.

    A team row for a placement opens that colleague's panel; an aanvraag has no
    colleague, so it opens this one. Reached only through
    ``resolve_aanvraag_panel``, which keeps this to real vacancies.
    """
    assignment = service.assignment
    role = aanvraag_role(service)
    team_rows = visible_service_rows(assignment, request)
    data = {
        "team_text": team_names_text(team_rows),
        "panel_content_template": "parts/aanvraag_panel_content.html",
        "panel_title": f"Aanvraag: {role}" if role else "Aanvraag",
        "heading": role or "Rol niet ingevuld",
        "close_url": build_close_url(request),
        "service": service,
        "assignment": assignment,
        "assignment_url": build_panel_url(request, opdracht=assignment.public_id),
        "period_text": request_period_text(service) or "Geen periode opgegeven",
        # A member the OTYS import keeps is read-only, even on a Wies opdracht.
        "user_can_edit_team": has_permission(Verb.UPDATE, assignment, request.user, AssignmentEditables.services)
        and service.is_wies_sourced,
        "external_source": external_source(assignment) or external_source(service),
        # Said only to whoever would otherwise have had the pencil.
        "show_source_notes": has_permission_regardless_of_source(
            Verb.UPDATE, assignment, request.user, AssignmentEditables.services
        ),
        # The sheet sits on this panel, so saving or going back lands here again.
        "edit_url": build_panel_url(request, aanvraag=service.public_id, bewerken=1),
    }
    # ?bewerken=1: the aanvraag's edit sheet, for a team editor only.
    if request.GET.get("bewerken") == "1":
        row = _team_row(team_rows, str(service.public_id))
        sheet = build_service_edit_sheet(row, request, back_text=data["panel_title"]) if row else None
        if sheet is not None:
            data.update(sheet)
    return data


def assignment_create_button(request):
    """The "Opdracht invoeren" action, or None without the permission.

    Same button and same ``?nieuwe-opdracht`` panel as the Aanvragen list, so
    entering an assignment works identically wherever a business manager is.
    """
    if not request.user.has_perm("core.add_assignment"):
        return None
    return {
        "button_text": "Opdracht invoeren",
        "attrs": {
            "hx-get": build_panel_url(request, **{"nieuwe-opdracht": ""}),
            "hx-target": "#side-panel-content",
            "hx-swap": "innerHTML",
            "hx-push-url": "true",
        },
    }


def assignment_create_panel(request):
    """panel_data for the empty create form, or None when it does not apply.

    Without the permission it falls away silently: these are list pages, not a
    403.
    """
    if request.GET.get("nieuwe-opdracht") is None or not request.user.has_perm("core.add_assignment"):
        return None

    form_cls, initial = build_combined_form_class(assignment_create_specs())
    # Prefill: the creator is usually the BM themselves.
    if getattr(request.user, "colleague", None):
        initial["owner"] = request.user.colleague
    return build_assignment_create_panel_data(request, form_cls(initial=initial))


def resolve_side_panel(request, *, allow_create=False):
    """panel_data for the panel the URL opens, or None.

    One order for every page: the create form (no object, so first), then
    ?aanvraag, ?opdracht, ?collega. A miss 404s on the HTMX panel request
    (see resolve_panel_object); a full-page load just shows no panel.
    """
    if allow_create and (create_panel := assignment_create_panel(request)) is not None:
        return create_panel
    if service_id := request.GET.get("aanvraag"):
        service = resolve_aanvraag_panel(request, service_id)
        return build_aanvraag_panel_data(service, request) if service else None
    if assignment_id := request.GET.get("opdracht"):
        assignment = resolve_panel_object(request, Assignment, assignment_id, select_related=("owner",))
        return build_assignment_panel_data(assignment, request) if assignment else None
    if colleague_id := request.GET.get("collega"):
        colleague = resolve_panel_object(request, Colleague, colleague_id)
        return build_colleague_panel_data(colleague, request) if colleague else None
    return None


def side_panel_response(request, *, allow_create=False) -> TemplateResponse:
    """The panel partial for an htmx panel request (see ``is_side_panel_request``).

    The panel templates read nothing but ``panel_data``, so a list view returns
    this before it builds its page. An unknown object still 404s, in
    ``resolve_side_panel``. A request with no panel to open (no panel param, or
    the create form without the permission) gets the "Niet gevonden" panel.
    """
    panel_data = resolve_side_panel(request, allow_create=allow_create)
    if panel_data is None:
        return TemplateResponse(request, "parts/assignment_panel_content.html", {"panel_data": None})
    return TemplateResponse(request, panel_data["panel_content_template"], {"panel_data": panel_data})


def build_placement_edit_panel_data(placement, request, *, only=None, form=None, parent_url=None, back_text=None):
    """Context for the placement edit child sheet, or None without edit rights.

    The single source for this sheet: the open-GET path merges the returned dict
    onto the host panel (opdracht or colleague), and the invalid-POST path
    renders it directly. Pass the bound ``form`` (and the sanitised
    ``parent_url``) to re-render a submitted form with its errors instead of a
    fresh one. ``only`` narrows the form to one row of the panel (``?veld=`` on
    a POST). ``back_text`` names the host panel; it defaults to the opdracht.
    """
    only = only or request.GET.get("veld") or None
    if parent_url is None:
        parent_url = rebuild_url(request.path, request.GET, drop=("bewerken", "veld"))
    specs = placement_edit_specs(placement, request.user, only=only)
    if not specs:
        return None
    if form is None:
        form_cls, initial = build_combined_form_class(specs)
        form = form_cls(initial=initial)
    # only="skill" reaches here from the own-role sheet alone, whose viewer
    # lacks the UPDATE the skill field needs: it is always the taken sheet.
    heading = "Taken wijzigen" if only == "skill" else "Teamlid wijzigen"
    return {
        "panel_content_template": "parts/placement_edit_panel_content.html",
        "colleague": placement.colleague,
        "service": placement.service,
        "form": form,
        "edit_heading": heading,
        "back_text": back_text or placement.service.assignment.name,
        "parent_url": parent_url,
        "edit_url": reverse("placement-edit", args=[placement.public_id]) + (f"?veld={only}" if only else ""),
    }


def build_assignment_edit_panel_data(assignment, request, *, form=None, parent_url=None):
    """Context for the assignment edit child sheet, or None without edit rights.

    The team is a formset and does not fit this flat form, so it keeps a child
    sheet of its own.

    The single source for this sheet (see ``build_placement_edit_panel_data``):
    pass the bound ``form`` + sanitised ``parent_url`` to re-render an invalid
    submission instead of a fresh form.
    """
    only = request.GET.get("veld") or None
    specs = assignment_edit_specs(assignment, request.user, only=only)
    if not specs:
        return None
    if form is None:
        form_cls, initial = build_combined_form_class(specs)
        form = form_cls(initial=initial)
    return {
        "panel_content_template": "parts/assignment_edit_panel_content.html",
        "assignment": assignment,
        "form": form,
        # Single-field sheet: the title names that field ("Business Manager wijzigen").
        "edit_heading": f"{spec_label(AssignmentEditables, specs[0][1])} wijzigen" if only else "Opdracht wijzigen",
        "parent_url": parent_url
        if parent_url is not None
        else rebuild_url(request.path, request.GET, drop=("bewerken", "veld")),
        "edit_url": reverse("assignment-edit", args=[assignment.public_id]) + (f"?veld={only}" if only else ""),
    }


def build_assignment_member_panel_data(
    assignment, request, *, member_form, member_heading, parent_url=None, back_text=None
):
    """Context for the team member child sheet, or None without rights.

    The single source for this sheet. On open (GET) the host panel passes a
    fresh ``member_form`` (``build_service_edit_sheet`` for an existing member,
    ``?toevoegen=`` for a new one); on an invalid POST the bound one and the
    sanitised ``parent_url``. ``parent_url`` defaults to the current URL minus
    the edit modifier: the host panel. ``back_text`` names that panel; it
    defaults to the opdracht.
    """
    spec = AssignmentEditables.services
    if not has_permission(Verb.UPDATE, assignment, request.user, spec):
        return None

    if parent_url is None:
        parent_url = rebuild_url(request.path, request.GET, drop=("bewerken", "toevoegen", "veld"))
    return {
        "panel_content_template": "parts/assignment_member_edit_panel_content.html",
        "assignment": assignment,
        "member_form": member_form,
        "member_heading": member_heading,
        "parent_url": parent_url,
        "back_text": back_text or assignment.name,
        "member_edit_url": reverse("assignment-member-edit", args=[assignment.public_id]),
    }
