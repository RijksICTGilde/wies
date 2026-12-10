import csv
import logging
from io import StringIO

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import DataError, IntegrityError, transaction
from django.db.models import Q
from django.urls import reverse

from wies.core.errors import EmailNotAvailableError, InvalidEmailDomainError
from wies.core.models import Colleague, Placement, Suborganization
from wies.core.querysets import annotate_placement_dates
from wies.core.roles import (
    ROLE_BUSINESS_MANAGER,
    ROLE_CONSULTANT,
    ROLE_LABELS,
    ROLE_USER_ADMIN,
    may_change_email,
    may_grant,
    role_label,
)
from wies.core.services import mail
from wies.core.services.access_requests import close_pending_for
from wies.core.services.assignments import member_audit_event
from wies.core.services.events import create_event
from wies.core.services.suborganizations import get_suborganization_by_name, renamed_column_errors
from wies.core.services.urls import site_url

User = get_user_model()

logger = logging.getLogger(__name__)

# The role columns of the user CSV, by the header a file writes: labels, not keys,
# so an import file stays readable (``docs/roles.md``). Both renamed roles keep
# the header existing import files were written with, because a header that matches
# nothing is skipped in silence: dropping one would import those rows without the
# role and without saying so.
CSV_ROLE_COLUMNS = {
    ROLE_LABELS[ROLE_USER_ADMIN]: ROLE_USER_ADMIN,
    ROLE_LABELS[ROLE_CONSULTANT]: ROLE_CONSULTANT,
    ROLE_LABELS[ROLE_BUSINESS_MANAGER]: ROLE_BUSINESS_MANAGER,
    "BDM": ROLE_BUSINESS_MANAGER,
    "Beheerder": ROLE_USER_ADMIN,
}


def _role_columns(fieldnames) -> dict[str, str]:
    """``{header as the file writes it: role key}``, for the role columns present."""
    wanted = {header.lower(): key for header, key in CSV_ROLE_COLUMNS.items()}
    headers = ((name, (name or "").strip().lower()) for name in fieldnames or ())
    return {name: wanted[key] for name, key in headers if key in wanted}


def is_allowed_email_domain(email: str) -> bool:
    """Check if the email address has an allowed domain."""
    allowed_domains = getattr(settings, "ALLOWED_EMAIL_DOMAINS", [])
    if not allowed_domains:
        return True
    return any(email.lower().endswith(domain) for domain in allowed_domains)


def validate_email_domain(email: str, *, user_facing: bool = False) -> None:
    """Validate email domain. Raises InvalidEmailDomainError if invalid."""
    if not is_allowed_email_domain(email):
        raise InvalidEmailDomainError(email, user_facing=user_facing)


def find_or_create_colleague_for_user(user, first_name, last_name, email, *, source):
    """
    Link a colleague with the given source to the given user. If the user is
    already linked to a colleague, update it in place. Otherwise reuse an
    unlinked colleague matching the email case-insensitively and the given
    source. Otherwise create a new one. Colleagues from other sources are left
    alone.
    """
    name = f"{first_name} {last_name}"

    existing = Colleague.objects.filter(user=user).first()
    if existing is not None:
        existing.name = name
        existing.email = email
        existing.save(update_fields=["name", "email"])
        return existing

    unlinked = Colleague.objects.filter(email__iexact=email, user__isnull=True, source=source).order_by("id").first()
    if unlinked is not None:
        unlinked.user = user
        unlinked.name = name
        unlinked.email = email
        unlinked.save(update_fields=["user", "name", "email"])
        return unlinked

    return Colleague.objects.create(user=user, name=name, email=email, source=source)


def _apply_groups(user, groups, updater) -> list:
    """Sets the user's roles, keeping the ones the updater may not grant.

    Returns the roles the user ends up with, in label order."""
    new = {g for g in groups if may_grant(updater, g.name)}
    new |= {g for g in user.groups.all() if not may_grant(updater, g.name)}
    user.groups.set(new)
    return sorted(new, key=lambda g: role_label(g.name))


def create_user(
    creator: User,
    first_name,
    last_name,
    email,
    labels=None,
    groups=None,
    suborganization=None,
    request=None,
):
    """Creates the person and the roles asked for, by the user form or the CSV import.

    Refuses an address in ``STAFF_EMAILS`` to anyone but the Applicatiebeheerder
    (``may_change_email``, ``docs/roles.md``).

    :param creator: can be None when user create is triggered from system itself
    :param request: optional, for logging client IP + User-Agent on the audit event
    """

    if groups is None:
        groups = []

    # Validate email domain
    validate_email_domain(email)

    if not may_change_email(creator, "", email):
        msg = "Only an Applicatiebeheerder may create a user on an Applicatiebeheerder's address"
        raise PermissionDenied(msg)

    if User.objects.filter(email__iexact=email).exists():
        raise EmailNotAvailableError(email)

    user = User.objects.create_user(
        email=email,
        first_name=first_name,
        last_name=last_name,
    )

    colleague = find_or_create_colleague_for_user(user, first_name, last_name, email, source="wies")

    label_names = []
    if labels is not None:
        colleague.labels.set(labels)
        label_names = [label.name for label in labels]
    if suborganization is not None:
        colleague.suborganization = suborganization
        colleague.save(update_fields=["suborganization"])
    groups = _apply_groups(user, groups, creator)

    context = {
        "email": email,
        "first_name": first_name,
        "last_name": last_name,
        "label_names": label_names,
        "suborganization_name": suborganization.name if suborganization else None,
        "group_names": [role_label(group.name) for group in groups],
    }
    create_event(
        object_type="User",
        action="create",
        source="user",
        object_id=user.id,
        user=creator,
        request=request,
        context=context,
    )
    close_pending_for(user, creator, request)

    return user


def send_welcome_mail(user: User, request=None) -> bool:
    """Tells a new user they can log in; False when the relay refused it."""
    body = (
        f"Hoi {user.first_name},\n\n"
        f"Je bent toegevoegd aan Wies en kunt nu inloggen via {site_url(reverse('login'), request)}\n\n"
        "Heb je een vraag? Antwoord dan op deze e-mail.\n\n"
        "Groet,\nTeam Wies"
    )
    return mail.send(user.email, "Je hebt toegang tot Wies", body)


def update_user(
    updater, user, first_name, last_name, email, labels=None, groups=None, suborganization=None, request=None
):
    """Updates the person, and their roles when the caller passed any.

    :param updater: user that performs the update action. Can be None if done by system
    :param groups: the roles the user must end up with, or None to leave them alone
    :param suborganization: the colleague's onderdeel (a Suborganization), or None to clear it
    :param request: optional, for logging client IP + User-Agent on the audit event
    """

    # Validate email domain
    validate_email_domain(email)

    other_user = User.objects.filter(email__iexact=email).exclude(pk=user.pk).first()
    if other_user is not None:
        raise EmailNotAvailableError(email)

    # Read the stored address: a ModelForm has already written the new one onto ``user``.
    stored_email = User.objects.values_list("email", flat=True).get(pk=user.pk)
    if not may_change_email(updater, stored_email, email):
        msg = "Only an Applicatiebeheerder may move an Applicatiebeheerder's address"
        raise PermissionDenied(msg)

    user.first_name = first_name
    user.last_name = last_name
    user.email = email
    user.save()

    colleague = find_or_create_colleague_for_user(user, first_name, last_name, email, source="wies")

    label_names = []
    if labels is not None:
        colleague.labels.set(labels)
        label_names = [label.name for label in labels]
    colleague.suborganization = suborganization
    colleague.save(update_fields=["suborganization"])

    context = {
        "first_name": first_name,
        "last_name": last_name,
        "email": email,
        "label_names": label_names,
        "suborganization_name": colleague.suborganization.name if colleague.suborganization else None,
    }
    if groups is not None:
        context["group_names"] = [role_label(group.name) for group in _apply_groups(user, groups, updater)]
    create_event(
        object_type="User",
        action="update",
        source="user",
        object_id=user.id,
        user=updater,
        request=request,
        context=context,
    )
    return user


def create_users_from_csv(creator, csv_content: str, request=None):
    """
    Create users from a CSV file.

    Expected CSV columns:
    - first_name (required)
    - last_name (required)
    - email (required)
    - suborganization (optional, name of the colleague's Suborganization; must already exist)
    - one column per role in ``CSV_ROLE_COLUMNS``, each "y" or "n"

    A role the importer may not grant is not applied and is reported per row
    (``_apply_groups``); the row itself still lands. A row on a ``STAFF_EMAILS``
    address fails validation instead and, like every other row error, stops the
    whole file.

    Returns a dictionary with:
    - success: True if all users imported, False if validation errors
    - users_created: Number of users created
    - errors: List of validation error messages (empty if success=True)

    Pass `request` (when available) to log the client IP + User-Agent on each
    created user's audit event for BIO device logging; extraction is best-effort.
    """

    try:
        delimiter = csv.Sniffer().sniff(csv_content[:1024], delimiters=",;").delimiter
    except csv.Error:
        # Empty input or single column with no delimiter — fall back to ',' and
        # let the headers/required-columns checks below produce the user-facing error.
        delimiter = ","
    csv_reader = csv.DictReader(StringIO(csv_content), delimiter=delimiter)

    # Validate required columns
    required_columns = {"first_name", "last_name", "email"}

    if not csv_reader.fieldnames:
        return {
            "success": False,
            "users_created": 0,
            "errors": ["CSV file is empty or has no headers."],
        }

    role_columns = _role_columns(csv_reader.fieldnames)
    csv_columns = set(csv_reader.fieldnames)
    missing_columns = required_columns - csv_columns

    if missing_columns:
        return {
            "success": False,
            "users_created": 0,
            "errors": [f"Verplichte kolommen ontbreken: {', '.join(sorted(missing_columns))}"],
        }

    renamed_errors = renamed_column_errors(csv_reader.fieldnames)
    if renamed_errors:
        return {"success": False, "users_created": 0, "errors": renamed_errors}

    # Read all rows and validate
    rows = []
    errors = []
    emails_found = set()

    for row_num, row in enumerate(csv_reader, start=2):  # Start at 2 (1 is header)
        row_errors = []

        if not row.get("first_name", "").strip():
            row_errors.append(f"Rij {row_num}: first_name is verplicht")
        if not row.get("last_name", "").strip():
            row_errors.append(f"Rij {row_num}: last_name is verplicht")
        if not row.get("email", "").strip():
            row_errors.append(f"Rij {row_num}: email is verplicht")

        email = row.get("email", "").strip()
        if email:
            try:
                validate_email(email)
            except ValidationError:
                row_errors.append(f"Rij {row_num}: ongeldig e-mailadres '{email}'")

            if not is_allowed_email_domain(email):
                allowed_domains = getattr(settings, "ALLOWED_EMAIL_DOMAINS", [])
                domains_str = ", ".join(allowed_domains)
                row_errors.append(
                    f"Rij {row_num}: e-mailadres '{email}' heeft een niet-toegestaan domein. Toegestaan: {domains_str}"
                )

            # ``create_user`` refuses this one as well, but from inside the atomic
            # block: a single such row would roll the whole import back with nothing
            # to show for it, so name the row here like every other check does.
            if not may_change_email(creator, "", email):
                row_errors.append(
                    f"Rij {row_num}: alleen een applicatiebeheerder mag een gebruiker toevoegen op '{email}'"
                )

        for column in role_columns:
            value = (row.get(column) or "").strip()
            if value.lower() not in {"y", "n", ""}:
                row_errors.append(f"Rij {row_num}: {column} moet 'y' of 'n' zijn, niet '{row[column]}'")

        suborganization_name = row.get("suborganization", "").strip()
        if suborganization_name and not Suborganization.objects.filter(name__iexact=suborganization_name).exists():
            row_errors.append(f"Rij {row_num}: onbekend onderdeel '{suborganization_name}'")

        if email:
            email_key = email.lower()
            if email_key in emails_found:
                row_errors.append(f"Rij {row_num}: e-mailadres '{email}' staat dubbel in het bestand")
            else:
                emails_found.add(email_key)

        if row_errors:
            errors.extend(row_errors)
        else:
            rows.append((row_num, row))

    if errors:
        return {
            "success": False,
            "users_created": 0,
            "errors": errors,
        }

    users_created = 0
    access_requests_approved = 0
    suborg_mapping = {}  # mapping from str to Suborganization, to avoid many DB queries

    try:
        with transaction.atomic():
            # Get the groups of the file's role columns once
            groups_dict = {key: Group.objects.get(name=key) for key in set(role_columns.values())}

            for row_num, row in rows:
                first_name = row["first_name"].strip()
                last_name = row["last_name"].strip()
                email = row["email"].strip()
                suborganization_name = row.get("suborganization", "").strip()

                # Resolve the colleague's suborganization from the "suborganization" column.
                # Names are validated to exist above; look up case-insensitively, never create.
                suborganization = None
                if suborganization_name:
                    if suborganization_name not in suborg_mapping:
                        suborg_mapping[suborganization_name] = get_suborganization_by_name(suborganization_name)
                    suborganization = suborg_mapping[suborganization_name]

                groups_to_assign = [
                    groups_dict[key]
                    for column, key in role_columns.items()
                    if (row.get(column) or "").strip().lower() == "y"
                ]

                existing_user = User.objects.filter(email__iexact=email).first()
                if existing_user:
                    # Skip existing users
                    errors.append(f"Gebruiker met e-mailadres '{email}' bestaat al, overgeslagen")
                    continue

                user = create_user(
                    creator,
                    first_name=first_name,
                    last_name=last_name,
                    email=email,
                    suborganization=suborganization,
                    groups=groups_to_assign,
                    request=request,
                )
                users_created += 1
                access_requests_approved += user.access_requests.exists()
                # No column asks for a role the importer may not grant today; this
                # keeps a privileged column added later from being dropped silently.
                dropped = {g.name for g in groups_to_assign} - set(user.groups.values_list("name", flat=True))
                if dropped:
                    errors.append(
                        f"Rij {row_num}: {', '.join(sorted(role_label(name) for name in dropped))} niet toegekend; "
                        "alleen een applicatiebeheerder mag die rol geven"
                    )
    except (DataError, IntegrityError) as e:
        logger.warning("User-CSV import failed with a data error", exc_info=e)
        return {
            "success": False,
            "users_created": 0,
            "errors": ["Er ging iets mis bij het verwerken van het bestand. Controleer de waarden in het CSV-bestand."],
        }

    return {
        "success": True,
        "users_created": users_created,
        "access_requests_approved": access_requests_approved,
        "errors": errors,  # May contain warnings when success is True
    }


def contract_period_event(request, period, action, before=None):
    """Logs a contract-period change on the colleague the hours belong to.

    On the colleague, not the user: the colleague outlives the user, and the
    hours of someone who has left are exactly what must stay traceable. Nothing
    displays these events yet.
    """
    after = None if action == "delete" else contract_period_snapshot(period)
    create_event(
        object_type="Colleague",
        action="update",
        source="user",
        object_id=period.colleague_id,
        user=request.user,
        request=request,
        context={"field_name": "contract_periods", "action": action, "before": before, "after": after},
    )


def contract_period_snapshot(period):
    return {
        "hours_per_week": period.hours_per_week,
        "start_date": period.start_date.isoformat(),
        "end_date": period.end_date.isoformat() if period.end_date else None,
    }


def close_contract_periods(colleague, day):
    """Ends the colleague's contract on ``day``: the running period stops there
    and periods still to start go.

    Called when the user is removed. The colleague stays with their placements
    and leaves Bezetting with the user; ending the contract keeps the colleague
    panel and the history honest about when the hours stopped.

    Returns what changed, for the audit event: the period that now ends on
    ``day`` (or None) and the periods that were dropped. With ``day`` before the
    start of the current period that one is dropped and an earlier one ends.
    """
    running = (
        colleague.contract_periods.filter(start_date__lte=day)
        .filter(Q(end_date__isnull=True) | Q(end_date__gt=day))
        .first()
    )
    if running is not None:
        running.end_date = day
        running.save(update_fields=["end_date"])
    later = list(colleague.contract_periods.filter(start_date__gt=day))
    colleague.contract_periods.filter(pk__in=[p.pk for p in later]).delete()
    return running, later


def close_placements(colleague, day, request):
    """Ends the colleague's placements on ``day``: a running one stops there and
    one still to start goes, like the contract periods.

    Without this the placements run on after the person left, and Bezetting
    (which no longer lists them) and any forecast built on the hours count work
    nobody does. A placement that follows the opdracht's period gets its own
    period first, with the start it had, so the opdracht and the team mates on
    it keep theirs. One that ended before ``day`` is left as it was.

    Per opdracht the changes run inside ``member_audit_event``, so its timeline
    shows them exactly as it would a team change made by hand, with the
    beheerder who removed the user as the author.

    Returns the placements that now end on ``day`` and the ones that were dropped.
    """
    placements = annotate_placement_dates(colleague.placements.select_related("service__assignment", "service__skill"))
    by_assignment: dict = {}
    for placement in placements:
        by_assignment.setdefault(placement.service.assignment, []).append(placement)

    ended, dropped = [], []
    for assignment, group in by_assignment.items():
        with member_audit_event(request, assignment):
            to_drop = []
            for placement in group:
                start, end = placement.actual_start_date, placement.actual_end_date
                if start is not None and start > day:
                    to_drop.append(placement)
                elif end is None or end > day:
                    placement.period_source = Placement.PLACEMENT
                    placement.specific_start_date = start
                    placement.specific_end_date = day
                    placement.save(update_fields=["period_source", "specific_start_date", "specific_end_date"])
                    ended.append(placement)
            Placement.objects.filter(pk__in=[p.pk for p in to_drop]).delete()
            dropped.extend(to_drop)
    return ended, dropped
