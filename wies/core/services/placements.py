import datetime as dt
import logging
import uuid
import zipfile
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass, field

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import DataError, IntegrityError, transaction
from django.db.models import Q
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from wies.core.editables.assignment import AssignmentEditables, sort_organization_rows
from wies.core.editables.placement import PlacementEditables
from wies.core.editables.service import ServiceEditables
from wies.core.models import (
    Assignment,
    AssignmentOrganizationUnit,
    Colleague,
    OrganizationUnit,
    Placement,
    Service,
    Skill,
    Suborganization,
)
from wies.core.permission_engine import Verb, has_permission
from wies.core.roles import may_change_email
from wies.core.services.events import create_event
from wies.core.services.inline_edit_save import save_edit_specs
from wies.core.services.organizations import get_excluded_org_ids, organization_for_url
from wies.core.services.users import create_user, find_or_create_colleague_for_user, is_allowed_email_domain

User = get_user_model()

logger = logging.getLogger(__name__)


def parse_date_dmy(date_str: str) -> dt.date:
    """Parses a DD-MM-YYYY date string into a ``datetime.date``."""
    day, month, year = date_str.split("-")
    return dt.date(int(year), int(month), int(day))


def filter_placements_by_period(queryset, period_from, period_to):
    """Filters the queryset down to placements overlapping ``period_from``..``period_to``."""
    return queryset.filter(
        Q(actual_start_date__lte=period_to)
        & Q(actual_end_date__gte=period_from)
        & Q(actual_start_date__isnull=False)
        & Q(actual_end_date__isnull=False)
    )


def filter_placements_by_min_end_date(queryset, min_end_date):
    return queryset.filter(Q(actual_end_date__gte=min_end_date) | Q(actual_end_date__isnull=True))


def filter_visible_placements(queryset, today):
    """Filters the overview list ("Wie zit waar?") down to active placements only.

    The list is a current-state overview: it shows only placements that have
    started and not yet ended, for every viewer alike. Ended placements (history)
    and not-yet-started ones (planned) are shown on the colleague profile and the
    side panels instead — see ``evaluate_placement_visibility``.

    Requires ``annotate_placement_dates`` to have been applied first.
    """
    queryset = filter_placements_by_min_end_date(queryset, today)
    started = Q(actual_start_date__isnull=True) | Q(actual_start_date__lte=today)
    return queryset.filter(started)


# The opdracht import file, by the header it writes (``opdracht_import_voorbeeld.xlsx``,
# ``static/opdracht_import_toelichting.html``). Headers match case-insensitively: the
# example itself mixes ``Consultant - Rol`` and ``Consultant - email``.
COL_NAME = "Opdracht - naam"
COL_DESCRIPTION = "Opdracht - omschrijving"
COL_OWNER_FIRST_NAME = "Business manager - voornaam"
COL_OWNER_LAST_NAME = "Business manager - achternaam"
COL_OWNER_EMAIL = "Business manager - email"
COL_OWNER_SUBORGANIZATION = "Business manager - onderdeel"
COL_CLIENT_1 = "Opdrachtgever 1 URL"
COL_CLIENT_2 = "Opdrachtgever 2 URL"
COL_CLIENT_3 = "Opdrachtgever 3 URL"
COL_START_DATE = "Opdracht - startdatum"
COL_END_DATE = "Opdracht - einddatum"
COL_PROJECT_ID = "Project - id"
COL_PLACEMENT_ID = "Plaatsing - id"
COL_SKILL = "Consultant - Rol"
COL_COLLEAGUE_FIRST_NAME = "Consultant - Voornaam"
COL_COLLEAGUE_LAST_NAME = "Consultant - Achternaam"
COL_COLLEAGUE_EMAIL = "Consultant - email"
COL_COLLEAGUE_SUBORGANIZATION = "Consultant - Onderdeel"
# Optional: the public id of a Wies opdracht (from its URL) the row's plaatsing joins.
# The opdracht stays Wies's own; the import only keeps the OTYS team members on it.
COL_WIES_ID = "Opdracht - Wies-id"

ASSIGNMENT_IMPORT_COLUMNS = (
    COL_NAME,
    COL_DESCRIPTION,
    COL_OWNER_FIRST_NAME,
    COL_OWNER_LAST_NAME,
    COL_OWNER_EMAIL,
    COL_OWNER_SUBORGANIZATION,
    COL_CLIENT_1,
    COL_CLIENT_2,
    COL_CLIENT_3,
    COL_START_DATE,
    COL_END_DATE,
    COL_PROJECT_ID,
    COL_PLACEMENT_ID,
    COL_SKILL,
    COL_COLLEAGUE_FIRST_NAME,
    COL_COLLEAGUE_LAST_NAME,
    COL_COLLEAGUE_EMAIL,
    COL_COLLEAGUE_SUBORGANIZATION,
)
OPTIONAL_IMPORT_COLUMNS = (COL_WIES_ID,)

# The columns the download adds to each row it gives back; the import ignores them.
ERROR_COLUMN = "Fout"
WARNING_COLUMN = "Waarschuwing"

# What the import writes: the OTYS source keeps the opdrachten out of a Business
# Manager's hands in Wies (``WIES_SOURCED``) and lets the next upload find them; the plaatsing-id sits in
# ``source_id`` of the service and its placement, the project-id in that of the
# opdracht. The OTYS API sync (``sync_all_otys_iir_records``) is not scheduled, so
# nothing else writes it; were it to run, its vacancy ids would share the
# opdracht's ``source_id`` with the project-ids.
IMPORT_SOURCE = "otys_iir"

# The column limits, from the fields they land in: a longer value would fail the
# whole import on save instead of the one row. ``_meta`` is Django's documented
# model-introspection API.
_SKILL_MAX_LENGTH = Skill._meta.get_field("name").max_length  # noqa: SLF001 (private member access) — see above
_NAME_MAX_LENGTH = Assignment._meta.get_field("name").max_length  # noqa: SLF001 (private member access) — see above
_EMAIL_MAX_LENGTH = User._meta.get_field("email").max_length  # noqa: SLF001 (private member access) — see above
_FIRST_NAME_MAX_LENGTH = User._meta.get_field("first_name").max_length  # noqa: SLF001 (private member access) — see above
_LAST_NAME_MAX_LENGTH = User._meta.get_field("last_name").max_length  # noqa: SLF001 (private member access) — see above
# The colleague's name is "<voornaam> <achternaam>", so the two share this limit.
_FULL_NAME_MAX_LENGTH = Colleague._meta.get_field("name").max_length  # noqa: SLF001 (private member access) — see above


@dataclass
class _Person:
    first_name: str
    last_name: str
    email: str
    suborganization: Suborganization | None


@dataclass
class _Row:
    number: int
    raw: dict[str, str]
    errors: list[str] = field(default_factory=list)
    name: str = ""
    description: str = ""
    owner: _Person | None = None
    clients: list[tuple[OrganizationUnit, str]] = field(default_factory=list)
    start_date: dt.date | None = None
    end_date: dt.date | None = None
    project_id: str = ""
    placement_id: str = ""
    skill: str = ""
    colleague: _Person | None = None
    wies_id: str = ""
    wies_assignment: Assignment | None = None


# A project's rows share ``("project", <project-id>)``; a row without one is ``("row", <row number>)``.
# Rows naming a Wies opdracht share ``("wies", <its public id>)``, whatever their project.
type _GroupKey = tuple[str, str]


class _RowValidator:
    """Turns one sheet row into a ``_Row``, collecting every problem rather than stopping at the first."""

    def __init__(self, creator):
        self.creator = creator
        self.excluded_org_ids = get_excluded_org_ids()
        self.suborganizations: dict[str, Suborganization | None] = {}
        self.organizations: dict[str, OrganizationUnit | None] = {}
        self.users: dict[str, bool] = {}
        self.wies_assignments: dict[str, Assignment | None] = {}

    def row(self, number: int, raw: dict[str, str], value) -> _Row:
        row = _Row(number=number, raw=raw)
        row.wies_id = value(COL_WIES_ID)
        if row.wies_id:
            row.wies_assignment = self._wies_assignment(row, row.wies_id)
            if row.wies_assignment is not None:
                # One spelling per opdracht: uuid.UUID also reads it without hyphens,
                # in capitals or in braces, and rows group and compare on this text.
                row.wies_id = str(row.wies_assignment.public_id)
        else:
            # A Wies opdracht keeps its own details, so its rows' opdracht columns are not read.
            self._opdracht_details(row, value)
        row.start_date = self._date(row, value(COL_START_DATE), "startdatum")
        row.end_date = self._date(row, value(COL_END_DATE), "einddatum")
        if row.start_date and row.end_date and row.end_date < row.start_date:
            # As the form refuses it (``_validate_period``): imported, it could not be fixed in Wies.
            row.errors.append("de einddatum ligt voor de startdatum")
        row.skill = value(COL_SKILL)
        if not row.skill:
            row.errors.append("de rol ontbreekt")
        elif len(row.skill) > _SKILL_MAX_LENGTH:
            row.errors.append(f"de rol '{row.skill}' is langer dan {_SKILL_MAX_LENGTH} tekens")
        row.colleague = self._person(
            row,
            "consultant",
            value(COL_COLLEAGUE_FIRST_NAME),
            value(COL_COLLEAGUE_LAST_NAME),
            value(COL_COLLEAGUE_EMAIL),
            value(COL_COLLEAGUE_SUBORGANIZATION),
        )
        row.project_id = value(COL_PROJECT_ID)
        row.placement_id = value(COL_PLACEMENT_ID)
        if not row.placement_id:
            row.errors.append("het plaatsing-id ontbreekt")
        return row

    def _opdracht_details(self, row: _Row, value) -> None:
        # A missing name is checked per opdracht (``_flag_missing_opdracht_name``):
        # a row of a project may leave it to another row.
        row.name = value(COL_NAME)
        if len(row.name) > _NAME_MAX_LENGTH:
            row.errors.append(f"de opdrachtnaam is langer dan {_NAME_MAX_LENGTH} tekens")
        row.description = value(COL_DESCRIPTION)
        row.owner = self._person(
            row,
            "business manager",
            value(COL_OWNER_FIRST_NAME),
            value(COL_OWNER_LAST_NAME),
            value(COL_OWNER_EMAIL),
            value(COL_OWNER_SUBORGANIZATION),
        )
        for column, role in ((COL_CLIENT_1, "PRIMARY"), (COL_CLIENT_2, "INVOLVED"), (COL_CLIENT_3, "INVOLVED")):
            organization = self._organization(row, value(column))
            if organization is not None:
                row.clients.append((organization, role))

    def _wies_assignment(self, row: _Row, text: str) -> Assignment | None:
        """The Wies opdracht with public id ``text``; an OTYS one is refused, as the import keeps those itself."""
        if text not in self.wies_assignments:
            try:
                public_id = uuid.UUID(text)
            except ValueError:
                public_id = None
            self.wies_assignments[text] = Assignment.objects.filter(public_id=public_id).first() if public_id else None
        assignment = self.wies_assignments[text]
        if assignment is None:
            row.errors.append(f"onbekende Wies-opdracht '{text}'")
            return None
        if not assignment.is_wies_sourced:
            row.errors.append(f"'{text}' is een opdracht uit OTYS, geen Wies-opdracht")
            return None
        return assignment

    @staticmethod
    def _date(row: _Row, text: str, label: str) -> dt.date | None:
        if not text:
            return None
        try:
            return parse_date_dmy(text)
        except ValueError:
            row.errors.append(f"ongeldige {label} '{text}', gebruik DD-MM-JJJJ")
            return None

    def _person(self, row: _Row, label: str, first_name, last_name, email, suborganization_name) -> _Person | None:
        suborganization = self._suborganization(row, suborganization_name)
        if not email:
            if first_name or last_name:
                row.errors.append(f"het e-mailadres van de {label} ontbreekt")
            return None
        problems = []
        try:
            validate_email(email)
        except ValidationError:
            problems.append(f"ongeldig e-mailadres '{email}' bij de {label}")
        else:
            if not is_allowed_email_domain(email):
                problems.append(f"het e-mailadres '{email}' van de {label} is geen overheidsadres")
            # Guards creating an account only: an existing one is linked as it is
            # (``_colleague_with_user``), so an Applicatiebeheerder on the file is fine.
            elif not may_change_email(self.creator, "", email) and not self._has_user(email):
                problems.append(f"alleen een applicatiebeheerder mag een gebruiker toevoegen op '{email}'")
        if len(email) > _EMAIL_MAX_LENGTH:
            problems.append(f"het e-mailadres van de {label} is langer dan {_EMAIL_MAX_LENGTH} tekens")
        if not first_name or not last_name:
            problems.append(f"voornaam en achternaam van de {label} zijn verplicht als het e-mailadres is ingevuld")
        elif len(first_name) > _FIRST_NAME_MAX_LENGTH:
            problems.append(f"de voornaam van de {label} is langer dan {_FIRST_NAME_MAX_LENGTH} tekens")
        elif len(last_name) > _LAST_NAME_MAX_LENGTH:
            problems.append(f"de achternaam van de {label} is langer dan {_LAST_NAME_MAX_LENGTH} tekens")
        elif len(f"{first_name} {last_name}") > _FULL_NAME_MAX_LENGTH:
            problems.append(
                f"voornaam en achternaam van de {label} zijn samen langer dan {_FULL_NAME_MAX_LENGTH - 1} tekens"
            )
        row.errors.extend(problems)
        if problems:
            return None
        return _Person(first_name, last_name, email, suborganization)

    def _has_user(self, email: str) -> bool:
        key = email.lower()
        if key not in self.users:
            self.users[key] = User.objects.filter(email__iexact=email).exists()
        return self.users[key]

    def _suborganization(self, row: _Row, name: str) -> Suborganization | None:
        if not name:
            return None
        key = name.lower()
        if key not in self.suborganizations:
            self.suborganizations[key] = Suborganization.objects.filter(name__iexact=name).first()
        if self.suborganizations[key] is None:
            row.errors.append(f"onbekend onderdeel '{name}'")
        return self.suborganizations[key]

    def _organization(self, row: _Row, url: str) -> OrganizationUnit | None:
        if not url:
            return None
        if url not in self.organizations:
            self.organizations[url] = organization_for_url(url)
        organization = self.organizations[url]
        if organization is None:
            row.errors.append(f"onbekende opdrachtgever '{url}'")
            return None
        if organization.id in self.excluded_org_ids:
            row.errors.append(f"deze organisatie kan niet als opdrachtgever worden gebruikt ({url})")
            return None
        return organization


# A ceiling on the rows read: a 50 MB xlsx is zipped and can unpack to far more, and
# the OTYS export holds a few hundred.
MAX_IMPORT_ROWS = 10_000


def _cell_text(value) -> str:
    """A cell as the text the row validator reads, as if typed in a CSV."""
    if value is None:
        return ""
    if isinstance(value, dt.datetime | dt.date):
        return value.strftime("%d-%m-%Y")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # A plaatsing-id typed as number: 10231, not 10231.0.
    return str(value)


def _read_assignment_xlsx(file):
    """``(header names, header lookup, rows)`` of the first sheet, or a list of errors when it can't be read."""
    try:
        workbook = load_workbook(file, read_only=True, data_only=True)
    except zipfile.BadZipFile, InvalidFileException, KeyError, OSError, ValueError:
        return ["Het bestand is geen geldig Excel-bestand (.xlsx)."]
    try:
        rows = workbook.worksheets[0].iter_rows(values_only=True)
        header = next(rows, None) or ()
        # A column without a header is no column of ours; Excel saves stray formatting as one.
        columns = [(index, _cell_text(name).strip()) for index, name in enumerate(header)]
        columns = [(index, name) for index, name in columns if name]
        if not columns:
            return ["Het Excel-bestand is leeg of heeft geen kolomnamen."]
        fieldnames = [name for _, name in columns]
        present = {name.lower(): name for name in fieldnames}
        missing = [column for column in ASSIGNMENT_IMPORT_COLUMNS if column.lower() not in present]
        if missing:
            return [f"Het Excel-bestand mist kolommen: {', '.join(missing)}."]
        raw_rows = []
        # Empty rows keep their place (row numbers in the errors match the sheet), but
        # only up to the last filled row: Excel may save thousands of formatted empty ones.
        pending_empty = 0
        for values in rows:
            row = {name: _cell_text(values[index]) if index < len(values) else "" for index, name in columns}
            if not any(value.strip() for value in row.values()):
                pending_empty += 1
                continue
            if len(raw_rows) + pending_empty >= MAX_IMPORT_ROWS:
                return [f"Het Excel-bestand heeft meer dan {MAX_IMPORT_ROWS} rijen."]
            raw_rows.extend(dict.fromkeys(fieldnames, "") for _ in range(pending_empty))
            pending_empty = 0
            raw_rows.append(row)
    finally:
        workbook.close()  # read_only keeps the file open until closed.
    headers = {column: present[column.lower()] for column in ASSIGNMENT_IMPORT_COLUMNS}
    headers.update({column: present[column.lower()] for column in OPTIONAL_IMPORT_COLUMNS if column.lower() in present})
    return fieldnames, headers, raw_rows


def create_assignments_from_xlsx(creator, file, request=None):
    """Brings the imported opdrachten in line with the first sheet of the Excel file.

    Rows sharing a project-id form one opdracht; a row without one is an opdracht
    of its own. Within a project the first row that fills in a detail decides it;
    a later row that differs is a warning, not an error. The project-id, else the plaatsing-ids, match opdrachten
    across uploads; the plaatsing-id matches rows: known ids update, new ones are
    created, missing ones are deleted (with their opdracht once empty).

    Rows with a Wies-id add their plaatsingen to that Wies opdracht instead: the
    opdracht keeps its own details and is never deleted, only its OTYS team members
    follow the file. The Wies-id is no detail but decides the opdracht, so unlike
    the details it is an error when a project's rows differ in it, an empty cell
    included (``_flag_inconsistent_wies_ids``).

    An opdracht with a faulty row is skipped as a whole. When a row has an error or
    a warning, ``annotated_rows`` holds the full file with an ``ERROR_COLUMN`` and a
    ``WARNING_COLUMN`` (each only when used) for download. A file with no valid
    opdracht changes nothing (``imported: False``), so an earlier import is never
    wiped. ``new_users`` lists accounts the import created.
    """
    read = _read_assignment_xlsx(file)
    if isinstance(read, list):
        return {"success": False, "imported": False, "errors": read, "annotated_rows": []}
    fieldnames, headers, raw_rows = read

    validator = _RowValidator(creator)
    groups: dict[_GroupKey, list[_Row]] = {}
    for number, raw in enumerate(raw_rows, start=2):  # Row 1 is the header.

        def value(column, raw=raw):
            # An optional column the file lacks reads as empty.
            return (raw.get(headers[column]) or "").strip() if column in headers else ""

        if not any((v or "").strip() for v in raw.values() if isinstance(v, str)):
            continue  # Spreadsheets save trailing empty rows; they mean nothing.
        row = validator.row(number, raw, value)
        if row.wies_id:
            key = ("wies", row.wies_id)
        elif row.project_id:
            key = ("project", row.project_id)
        else:
            key = ("row", str(number))
        groups.setdefault(key, []).append(row)
    if not groups:
        return {
            "success": False,
            "imported": False,
            "errors": ["Het bestand bevat geen opdrachten."],
            "annotated_rows": [],
        }
    _flag_duplicate_placement_ids(groups)
    _flag_inconsistent_wies_ids(groups)
    _flag_missing_opdracht_name(groups)

    errors = []
    reasons: dict[int, str] = {}  # row number → what the error column says
    valid_groups = {}
    skipped_groups = []
    for key, rows in groups.items():
        faulty = [row for row in rows if row.errors]
        if not faulty:
            valid_groups[key] = rows
            continue
        skipped_groups.append(rows)
        first_faulty = faulty[0].number
        for row in rows:
            errors.extend((row.number, f"Rij {row.number}: {error}") for error in row.errors)
            reasons[row.number] = "; ".join(row.errors) or f"opdracht overgeslagen: fout in rij {first_faulty}"
    errors = [message for _, message in sorted(errors, key=lambda error: error[0])]
    differences = sorted(w for rows in valid_groups.values() for w in _differing_opdracht_details(rows))
    warnings = [f"Rij {number}: {message}" for number, message in differences]
    cautions: dict[int, list[str]] = {}  # row number → what the warning column says
    for number, message in differences:
        cautions.setdefault(number, []).append(message)
    added = {ERROR_COLUMN: reasons, WARNING_COLUMN: {n: "; ".join(m) for n, m in cautions.items()}}
    added = {column: by_row for column, by_row in added.items() if by_row}
    annotated = {
        "annotated_rows": [
            {**raw, **{column: by_row.get(number, "") for column, by_row in added.items()}}
            for number, raw in enumerate(raw_rows, start=2)
        ]
        if added
        else [],
        # A file downloaded from an earlier import may still carry these columns: replace them, don't add a second.
        "annotated_fieldnames": [*(name for name in fieldnames if name not in (ERROR_COLUMN, WARNING_COLUMN)), *added],
    }
    if not valid_groups:
        return {"success": False, "imported": False, "errors": errors, **annotated}

    try:
        with transaction.atomic():
            counts, new_users = _sync_imported_assignments(creator, valid_groups, skipped_groups, request)
    except (DataError, IntegrityError, ValidationError, ValueError) as e:
        logger.warning("Opdracht import failed with a data error", exc_info=e)
        return {
            "success": False,
            "imported": False,
            "errors": ["Wies kon het bestand niet verwerken. Er is niets gewijzigd; de vorige import staat er nog."],
            "annotated_rows": [],
        }

    return {
        "success": not errors,
        "imported": True,
        **counts,
        "new_users": new_users,
        "errors": errors,
        "warnings": warnings,
        **annotated,
    }


def _flag_duplicate_placement_ids(groups: dict[_GroupKey, list[_Row]]) -> None:
    """A plaatsing-id names one record, so one on two rows is an error on both."""
    rows_by_id: dict[str, list[_Row]] = {}
    for rows in groups.values():
        for row in rows:
            if row.placement_id:
                rows_by_id.setdefault(row.placement_id, []).append(row)
    for placement_id, rows in rows_by_id.items():
        if len(rows) == 1:
            continue
        for row in rows:
            others = ", ".join(str(other.number) for other in rows if other is not row)
            row.errors.append(f"plaatsing-id '{placement_id}' staat ook op rij {others}")


def _flag_inconsistent_wies_ids(groups: dict[_GroupKey, list[_Row]]) -> None:
    """A project is one opdracht: its rows all name the same Wies opdracht, or none.

    An empty Wies-id differs too: unlike a detail it isn't left to another row, as
    it decides where the plaatsingen go, and a guess would put them on the wrong opdracht.
    """
    rows_by_project: dict[str, list[_Row]] = {}
    for rows in groups.values():
        for row in rows:
            if row.project_id:
                rows_by_project.setdefault(row.project_id, []).append(row)
    for rows in rows_by_project.values():
        if len({row.wies_id for row in rows}) > 1:
            for row in rows:
                row.errors.append(
                    f"rijen met hetzelfde project-id horen bij één opdracht en hebben dezelfde '{COL_WIES_ID}'"
                )


def _primary_client(row: _Row) -> OrganizationUnit | None:
    return next((organization for organization, role in row.clients if role == "PRIMARY"), None)


def _owner_identity(row: _Row) -> tuple | None:
    """The business manager as compared across rows: the e-mail decides the account, ignoring case."""
    owner = row.owner
    return owner and (owner.email.lower(), owner.first_name, owner.last_name, owner.suborganization)


# The opdracht's details, each by the label its error names and the value rows compare on.
_OPDRACHT_DETAILS = (
    (COL_NAME, lambda row: row.name),
    (COL_DESCRIPTION, lambda row: row.description),
    ("Business manager", _owner_identity),
    (COL_CLIENT_1, _primary_client),
)


def _flag_missing_opdracht_name(groups: dict[_GroupKey, list[_Row]]) -> None:
    """An opdracht needs a name, so a group where no row gives one is an error on its first row."""
    for key, rows in groups.items():
        if key[0] == "wies":
            continue  # The Wies opdracht keeps its own details; the rows don't give any.
        if not any(row.name for row in rows):
            rows[0].errors.append("de opdrachtnaam ontbreekt")


def _differing_opdracht_details(rows: list[_Row]) -> list[tuple[int, str]]:
    """``(row number, warning)`` for each row of a project that fills in a detail
    differently from the first row that does; that first row's value is the one used.

    Dates are no such detail: OTYS gives each plaatsing its own (``_period_fields``).
    """
    warnings = []
    for label, detail in _OPDRACHT_DETAILS:
        first: _Row | None = None
        for row in rows:
            current = detail(row)
            if not current:
                continue
            if first is None:
                first = row
            elif current != detail(first):
                warnings.append(
                    (row.number, f"een andere '{label}' dan rij {first.number}; die van rij {first.number} is gebruikt")
                )
    return warnings


def _merged(rows: list[_Row], attribute: str):
    """The detail from the first row that fills it in (``_differing_opdracht_details`` warns about the others)."""
    return next((getattr(row, attribute) for row in rows if getattr(row, attribute)), None)


def _opdracht_period(rows: list[_Row]) -> tuple[dt.date | None, dt.date | None]:
    """From the earliest start to the latest end of the project's rows."""
    starts = [row.start_date for row in rows if row.start_date]
    ends = [row.end_date for row in rows if row.end_date]
    return min(starts, default=None), max(ends, default=None)


def _period_fields(row: _Row, opdracht_period: tuple) -> tuple[dict, dict]:
    """The service's and the placement's period fields for a row.

    A row whose dates differ from the opdracht's gets a period of its own, stored as
    Team bewerken stores one: on the service and on its placement. An empty date on
    the row is the opdracht's.
    """
    start = row.start_date or opdracht_period[0]
    end = row.end_date or opdracht_period[1]
    if (start, end) == opdracht_period:
        return (
            {"period_source": Service.ASSIGNMENT, "specific_start_date": None, "specific_end_date": None},
            {"period_source": Placement.SERVICE, "specific_start_date": None, "specific_end_date": None},
        )
    return (
        {"period_source": Service.SERVICE, "specific_start_date": start, "specific_end_date": end},
        {"period_source": Placement.PLACEMENT, "specific_start_date": start, "specific_end_date": end},
    )


def _claim_assignments(
    groups: dict[_GroupKey, list[_Row]], services: dict[str, Service]
) -> dict[_GroupKey, Assignment | None]:
    """The imported opdracht each group updates, ``None`` for one to create.

    A group naming a Wies opdracht takes that one. A project first takes the
    opdracht carrying its project-id. Each remaining
    group takes the one most of its plaatsingen sit on, if no group took it
    already: that keeps an opdracht imported before the project-id existed, and
    lets a single plaatsing join a project. Project-ids go first so a plaatsing
    leaving a project can't take the project's opdracht with it. A Wies opdracht is
    never taken by vote: a row that lost its Wies-id would overwrite its details.
    """
    # The instance its services hold where it has any: the update then shows through
    # them, so the services' audit sees no change the opdracht's own events already log.
    loaded = {service.assignment_id: service.assignment for service in services.values()}
    by_project = {
        assignment.source_id: loaded.get(assignment.id, assignment)
        for assignment in Assignment.objects.filter(source=IMPORT_SOURCE).exclude(source_id="")
    }
    claims: dict[_GroupKey, Assignment | None] = {}
    claimed: set[int] = set()
    for key, rows in groups.items():
        if key[0] == "wies":
            assignment = rows[0].wies_assignment
        else:
            assignment = by_project.get(rows[0].project_id) if rows[0].project_id else None
        if assignment is not None:
            claims[key] = assignment
            claimed.add(assignment.id)
    for key, rows in groups.items():
        if key in claims:
            continue
        found: dict[int, Assignment] = {}
        votes: Counter[int] = Counter()
        for row in rows:
            service = services.get(row.placement_id)
            if (
                service is not None
                and service.assignment_id not in claimed
                and service.assignment.source == IMPORT_SOURCE
            ):
                found[service.assignment_id] = service.assignment
                votes[service.assignment_id] += 1
        claims[key] = found[votes.most_common(1)[0][0]] if votes else None
        if claims[key] is not None:
            claimed.add(claims[key].id)
    return claims


def _organization_rows(rows: list[_Row]) -> list[dict]:
    """The opdracht's clients as ``AssignmentEditables.organizations`` saves them; an org keeps its first role.

    Only the first row's opdrachtgever 1 is primary (``_differing_opdracht_details`` warns about the others).
    """
    seen = {}
    primary = next((client for row in rows if (client := _primary_client(row))), None)
    for row in rows:
        for organization, role in row.clients:
            if role == "PRIMARY" and organization != primary:
                continue
            seen.setdefault(organization.id, {"organization": organization, "role": role})
    return sort_organization_rows(seen.values())


def _sync_imported_assignments(
    creator, groups: dict[_GroupKey, list[_Row]], skipped: list[list[_Row]], request
) -> tuple[dict[str, int], list[dict]]:
    """Updates, creates and deletes the imported opdrachten so they match ``groups``.

    An opdracht in ``skipped`` (a faulty one) stays as the previous upload left it.

    Updates go through ``save_edit_specs``, like an edit in the UI: a field whose
    value is unchanged is not written and leaves no event. Returns the counts and
    the users it made, by name.
    """
    counts = dict.fromkeys(
        (
            "assignments_created",
            "assignments_updated",
            "assignments_deleted",
            "assignments_linked",
            "placements_created",
            "placements_updated",
            "placements_deleted",
            "open_services_created",
            "open_services_updated",
            "open_services_deleted",
            "users_created",
            "skills_created",
        ),
        0,
    )

    services = {
        service.source_id: service
        for service in Service.objects.filter(source=IMPORT_SOURCE)
        .exclude(source_id="")
        .select_related("assignment", "skill")
        .prefetch_related("placements__colleague")
    }

    colleagues: dict[str, Colleague] = {}
    new_users: list[dict] = []

    def colleague_for(person: _Person) -> Colleague:
        key = person.email.lower()
        if key not in colleagues:
            colleague, created = _colleague_with_user(creator, person, request)
            colleagues[key] = colleague
            counts["users_created"] += created
            if created:
                new_users.append({"name": colleague.name, "email": person.email})
        return colleagues[key]

    skills: dict[str, Skill] = {}

    def skill_for(name: str) -> Skill | None:
        if not name:
            return None
        if name not in skills:
            skills[name], created = Skill.objects.get_or_create(name=name)
            counts["skills_created"] += created
        return skills[name]

    claims = _claim_assignments(groups, services)
    kept_services, claimed = _left_by_skipped(skipped, services)
    in_file = {row.placement_id for rows in groups.values() for row in rows}
    leaving_taken = _taken_leaving(services, in_file, kept_services)
    for key, rows in groups.items():
        if key[0] == "wies":
            # Wies keeps the opdracht: only its OTYS team members follow the file.
            assignment = claims[key]
            period = (assignment.start_date, assignment.end_date)
            counts["assignments_linked"] += 1
        else:
            assignment, period = _sync_opdracht(creator, rows, claims[key], colleague_for, counts, request)
        claimed.add(assignment.id)

        for row in rows:
            skill = skill_for(row.skill)
            colleague = colleague_for(row.colleague) if row.colleague else None
            kind = "placements" if colleague else "open_services"
            service_period, placement_period = _period_fields(row, period)
            service = services.get(row.placement_id)
            if service is None:
                service = Service.objects.create(
                    assignment=assignment,
                    skill=skill,
                    description=leaving_taken.pop((assignment.id, colleague.id), "") if colleague else "",
                    source=IMPORT_SOURCE,
                    source_id=row.placement_id,
                    **service_period,
                )
                if colleague:
                    Placement.objects.create(
                        colleague=colleague,
                        service=service,
                        source=IMPORT_SOURCE,
                        source_id=row.placement_id,
                        **placement_period,
                    )
                counts[f"{kind}_created"] += 1
            elif _sync_service(
                creator, service, assignment, skill, colleague, (service_period, placement_period), request
            ):
                counts[f"{kind}_updated"] += 1
            kept_services.add(service.id)

    for service in Service.objects.filter(source=IMPORT_SOURCE).exclude(id__in=kept_services):
        counts["placements_deleted" if service.placements.exists() else "open_services_deleted"] += 1
        service.delete()

    for assignment in Assignment.objects.filter(source=IMPORT_SOURCE).exclude(id__in=claimed).only("id", "name"):
        assignment_id, name = assignment.id, assignment.name
        assignment.delete()
        create_event(
            object_type="Assignment",
            action="delete",
            source="user",
            object_id=assignment_id,
            user=creator,
            request=request,
            context={"assignment_name": name, "reason": "opdrachtimport"},
        )
        counts["assignments_deleted"] += 1

    return counts, sorted(new_users, key=lambda user: user["name"].lower())


def _sync_opdracht(creator, rows: list[_Row], assignment: Assignment | None, colleague_for, counts, request):
    """Creates or updates the imported opdracht of ``rows``; returns it with its period."""
    owner = _merged(rows, "owner")
    project_id = rows[0].project_id
    start_date, end_date = period = _opdracht_period(rows)
    fields = {
        "name": _merged(rows, "name"),
        "extra_info": _merged(rows, "description") or "",
        "start_date": start_date,
        "end_date": end_date,
        "owner": colleague_for(owner) if owner else None,
        "organizations": _organization_rows(rows),
    }
    if assignment is None:
        counts["assignments_created"] += 1
        return _create_imported_assignment(creator, fields, project_id, request), period
    if assignment.source_id != project_id:
        # Not a field anyone sees or edits, so no event: only the next upload reads it.
        assignment.source_id = project_id
        assignment.save(update_fields=["source_id"])
    specs = [
        (AssignmentEditables, spec, assignment)
        for spec in (
            *_texts_from_upload(assignment, fields),
            AssignmentEditables.period,
            AssignmentEditables.owner,
            AssignmentEditables.organizations,
        )
    ]
    counts["assignments_updated"] += save_edit_specs(request, specs, fields, user=creator)
    _remember_source_texts(assignment, fields)
    return assignment, period


def _left_by_skipped(skipped: list[list[_Row]], services: dict[str, Service]) -> tuple[set[int], set[int]]:
    """The service ids and opdracht ids of skipped opdrachten, found by plaatsing-id,
    Wies-id or project-id; the sync leaves them, with every service on them, as they were."""
    assignment_ids = {
        services[row.placement_id].assignment_id for rows in skipped for row in rows if row.placement_id in services
    }
    assignment_ids.update(row.wies_assignment.id for rows in skipped for row in rows if row.wies_assignment)
    project_ids = {rows[0].project_id for rows in skipped if rows[0].project_id}
    assignment_ids.update(
        Assignment.objects.filter(source=IMPORT_SOURCE, source_id__in=project_ids).values_list("id", flat=True)
    )
    service_ids = {service.id for service in services.values() if service.assignment_id in assignment_ids}
    return service_ids, assignment_ids


def _texts_from_upload(assignment: Assignment, fields: dict) -> list:
    """Name and description follow the upload until a consultant changes them in Wies.
    A text that changes in OTYS wins again: that is how a BM corrects it."""
    return [
        spec
        for spec, shown, given, incoming in (
            (AssignmentEditables.name, assignment.name, assignment.source_name, fields["name"]),
            (
                AssignmentEditables.extra_info,
                assignment.extra_info,
                assignment.source_description,
                fields["extra_info"],
            ),
        )
        if shown == given or incoming != given
    ]


def _taken_leaving(services: dict[str, Service], in_file: set[str], kept: set[int]) -> dict[tuple[int, int], str]:
    """Taken on the services this upload drops, by opdracht and colleague: a consultant
    back on the same opdracht under a new plaatsing-id keeps what they wrote."""
    return {
        (service.assignment_id, placement.colleague_id): service.description
        for service in services.values()
        if service.description and service.source_id not in in_file and service.id not in kept
        for placement in service.placements.all()
    }


def _remember_source_texts(assignment: Assignment, fields: dict) -> None:
    """Not a field anyone sees, so no event: only the next upload reads it."""
    if (assignment.source_name, assignment.source_description) != (fields["name"], fields["extra_info"]):
        assignment.source_name, assignment.source_description = fields["name"], fields["extra_info"]
        assignment.save(update_fields=["source_name", "source_description"])


def _create_imported_assignment(creator, fields: dict, project_id: str, request) -> Assignment:
    assignment = Assignment.objects.create(
        source=IMPORT_SOURCE,
        source_id=project_id,
        name=fields["name"],
        extra_info=fields["extra_info"],
        source_name=fields["name"],
        source_description=fields["extra_info"],
        start_date=fields["start_date"],
        end_date=fields["end_date"],
        owner=fields["owner"],
    )
    create_event(
        object_type="Assignment",
        action="create",
        source="user",
        object_id=assignment.id,
        user=creator,
        request=request,
        context={"assignment_name": assignment.name},
    )
    for row in fields["organizations"]:
        AssignmentOrganizationUnit.objects.create(
            assignment=assignment, organization=row["organization"], role=row["role"]
        )
    return assignment


def _sync_service(
    creator, service: Service, assignment: Assignment, skill, colleague, periods: tuple[dict, dict], request
) -> bool:
    """Brings an imported service and its placement in line with its row; True when anything changed.

    ``periods`` holds the service's and the placement's period fields (``_period_fields``).
    """
    service_period, placement_period = periods
    changed = False
    if service.assignment_id != assignment.id:
        # Not an Editable: in the UI a service never changes opdracht, in the file a row can.
        service.assignment = assignment
        service.save(update_fields=["assignment"])
        changed = True
    service_specs = [
        (ServiceEditables, spec, service)
        for spec in (
            ServiceEditables.skill,
            ServiceEditables.period_source,
            ServiceEditables.specific_start_date,
            ServiceEditables.specific_end_date,
        )
    ]
    placement = next(iter(service.placements.all()), None)
    if colleague != (placement.colleague if placement else None):
        # Taken are the consultant's own words: they leave with them, not pass to who follows.
        service_specs.append((ServiceEditables, ServiceEditables.description, service))
    changed |= save_edit_specs(
        request, service_specs, {"skill": skill, "description": "", **service_period}, user=creator
    )
    if colleague is None:
        if placement is not None:
            placement.delete()
            changed = True
    elif placement is None:
        Placement.objects.create(
            colleague=colleague, service=service, source=IMPORT_SOURCE, source_id=service.source_id, **placement_period
        )
        changed = True
    else:
        mirror = PlacementEditables.audit_mirror
        with mirror(placement, creator, request) if mirror else nullcontext():
            changed |= save_edit_specs(
                request,
                [
                    (PlacementEditables, PlacementEditables.colleague, placement),
                    (PlacementEditables, PlacementEditables.period, placement),
                ],
                {"colleague": colleague, **placement_period},
                user=creator,
            )
    return changed


def _colleague_with_user(creator, person: _Person, request) -> tuple[Colleague, bool]:
    """The person's colleague, linked to a user; a new user when the address has none.

    A new user gets no role. An existing one is left as it is: no role, name or onderdeel
    changes, only a colleague linked when it has none yet.
    """
    user = User.objects.filter(email__iexact=person.email).first()
    if user is None:
        user = create_user(
            creator,
            first_name=person.first_name,
            last_name=person.last_name,
            email=person.email,
            suborganization=person.suborganization,
            groups=[],
            request=request,
        )
        return Colleague.objects.get(user=user), True
    colleague = Colleague.objects.filter(user=user).first()
    if colleague is None:
        colleague = find_or_create_colleague_for_user(user, user.first_name, user.last_name, user.email, source="wies")
    return colleague, False


def placement_edit_specs(placement, user, only=None):
    """Returns the placement edit sheet's editable specs, each with its own object.

    Four fields across two models (Service.skill, Service.description,
    Service.hours_per_week, Placement.period). Only specs the user may UPDATE come back, so the form never
    shows a field that would be refused on save.

    ``only`` (a spec name) narrows it to one field, as with the assignment. "Rol"
    covers two specs, since the role and its description share a row.
    """
    service = placement.service
    candidates = [
        (ServiceEditables, ServiceEditables.skill, service),
        (ServiceEditables, ServiceEditables.description, service),
        (ServiceEditables, ServiceEditables.hours_per_week, service),
        (PlacementEditables, PlacementEditables.period, placement),
    ]
    if only is not None:
        # The role row shows the role with its description and hours below it,
        # so all three belong in the same form.
        wanted = {"skill", "description", "hours_per_week"} if only == "skill" else {only}
        candidates = [(s, spec, obj) for (s, spec, obj) in candidates if spec.name in wanted]
    return [(s, spec, obj) for (s, spec, obj) in candidates if has_permission(Verb.UPDATE, obj, user, spec)]


def save_placement_edit(request, placement, specs, cleaned_data):
    """Saves all specs in one transaction, with the same audit events as inline edit."""
    # A placement change has no audit type of its own; audit_mirror mirrors it as a
    # "Team" event on the assignment timeline, like the inline-edit flow (#393).
    mirror = PlacementEditables.audit_mirror
    with transaction.atomic(), mirror(placement, request.user, request) if mirror else nullcontext():
        save_edit_specs(request, specs, cleaned_data)
