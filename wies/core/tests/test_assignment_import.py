"""The opdracht Excel import: the format of ``opdracht_import_voorbeeld.xlsx``, a
re-upload syncing the earlier import by plaatsing-id, users for everyone in the
file, and a faulty opdracht skipped on its own with its rows offered as a download."""

import csv
import datetime as dt
import re
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from wies.core.models import (
    Assignment,
    AssignmentOrganizationUnit,
    Colleague,
    Event,
    OrganizationUnit,
    Placement,
    Service,
    Skill,
    Suborganization,
)
from wies.core.permission_engine import Verb, has_permission
from wies.core.roles import ROLE_BUSINESS_MANAGER, ROLE_USER_ADMIN
from wies.core.services.organizations import organization_for_url
from wies.core.services.placements import (
    ASSIGNMENT_IMPORT_COLUMNS,
    COL_WIES_ID,
    ERROR_COLUMN,
    IMPORT_SOURCE,
    OPTIONAL_IMPORT_COLUMNS,
    WARNING_COLUMN,
    create_assignments_from_xlsx,
)
from wies.core.tests.role_helpers import grant_business_manager, make_business_manager_user

User = get_user_model()

EXAMPLE_XLSX = Path(__file__).resolve().parents[1] / "static" / "opdracht_import_voorbeeld.xlsx"

BZK_URL = "https://organisaties.overheid.nl/9632/Binnenlandse_Zaken_en_Koninkrijksrelaties"
AZ_URL = "https://organisaties.overheid.nl/123/Algemene_Zaken"
BZ_URL = "https://organisaties.overheid.nl/2515/Buitenlandse_Zaken"
AIVD_URL = "https://organisaties.overheid.nl/9633/Algemene_Inlichtingen-_en_Veiligheidsdienst"

DEFAULT_ROW = {
    "Opdracht - naam": "Wies",
    "Opdracht - omschrijving": "Consultantportaal",
    "Business manager - voornaam": "Bea",
    "Business manager - achternaam": "Manager",
    "Business manager - email": "bea@rijksoverheid.nl",
    "Business manager - onderdeel": "",
    "Opdrachtgever 1 URL": "",
    "Opdrachtgever 2 URL": "",
    "Opdrachtgever 3 URL": "",
    "Opdracht - startdatum": "01-01-2026",
    "Opdracht - einddatum": "31-12-2026",
    "Consultant - Rol": "Developer",
    "Consultant - Voornaam": "Carl",
    "Consultant - Achternaam": "Consultant",
    "Consultant - email": "carl@rijksoverheid.nl",
    "Consultant - Onderdeel": "",
}


PLACEMENT_ID = "Plaatsing - id"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PROJECT_ID = "Project - id"


def _csv(*rows):
    """The rows of a sheet in the import's format, written as CSV text for brevity
    (``_xlsx`` makes the workbook); each row is a dict of overrides on ``DEFAULT_ROW``.

    A row without its own plaatsing-id gets ``P<position>``: unique in the file, and
    the same on a re-upload of a file with the rows in the same places. A row without
    its own project-id gets its opdracht name, so rows naming one opdracht form it.
    """
    out = StringIO()
    writer = csv.DictWriter(out, fieldnames=ASSIGNMENT_IMPORT_COLUMNS)
    writer.writeheader()
    for position, row in enumerate(rows, start=1):
        full = DEFAULT_ROW | {PLACEMENT_ID: f"P{position}"} | row
        full.setdefault(PROJECT_ID, full["Opdracht - naam"])
        writer.writerow(full)
    return out.getvalue()


def _xlsx(content: str | list[list]) -> bytes:
    """A workbook with ``content`` on its first sheet: CSV text from ``_csv``, or rows of
    cell values. An empty cell stays empty, as in a sheet someone filled in."""
    rows = list(csv.reader(StringIO(content))) if isinstance(content, str) else content
    workbook = Workbook()
    for row in rows:
        workbook.active.append([None if value == "" else value for value in row])
    out = BytesIO()
    workbook.save(out)
    return out.getvalue()


def _later_row(**overrides):
    """A follow-up row of an opdracht: only the name and the consultant columns."""
    blank = dict.fromkeys(
        (column for column in ASSIGNMENT_IMPORT_COLUMNS if column not in (PLACEMENT_ID, PROJECT_ID)), ""
    )
    return blank | {"Opdracht - naam": DEFAULT_ROW["Opdracht - naam"]} | overrides


EMPTY_ROW = "," * (len(ASSIGNMENT_IMPORT_COLUMNS) - 1) + "\n"

NO_CONSULTANT = {"Consultant - Voornaam": "", "Consultant - Achternaam": "", "Consultant - email": ""}


class ImportTestCase(TestCase):
    def setUp(self):
        for name in ("Rijks ICT Gilde", "Rijksconsultants", "I-Interim Rijk"):
            Suborganization.objects.get_or_create(name=name)
        self.bzk = OrganizationUnit.objects.create(name="BZK", system_id="9632", source_url=BZK_URL + "/")
        self.az = OrganizationUnit.objects.create(name="AZ", system_id="123", source_url=AZ_URL + "/")
        self.bz = OrganizationUnit.objects.create(name="BZ", system_id="2515", source_url=BZ_URL + "/")
        self.creator = make_business_manager_user()

    def run_import(self, content: str | bytes):
        """Imports ``content``: CSV text from ``_csv`` as a workbook, or the bytes of one."""
        return create_assignments_from_xlsx(
            self.creator, BytesIO(_xlsx(content) if isinstance(content, str) else content)
        )


class ExampleFileTest(ImportTestCase):
    def test_example_file_imports(self):
        result = self.run_import(EXAMPLE_XLSX.read_bytes())

        assert result["success"] is True, result["errors"]
        assert set(Assignment.objects.values_list("name", flat=True)) == {"Regelrecht", "Wies", "Cloud Migratie"}
        assert not Assignment.objects.exclude(source=IMPORT_SOURCE).exists()

        wies = Assignment.objects.get(name="Wies")
        assert wies.owner.email == "robbert.plant@rijksoverheid.nl"
        assert wies.extra_info.startswith("Consultantportaal")
        assert set(wies.services.values_list("skill__name", flat=True)) == {"Backend developer", "UX designer"}
        assert set(wies.organization_relations.values_list("organization", "role")) == {
            (self.bzk.id, "PRIMARY"),
            (self.az.id, "INVOLVED"),
        }

        cloud = Assignment.objects.get(name="Cloud Migratie")
        open_service = cloud.services.get()
        assert open_service.skill.name == "Cloud Engineer"
        assert not open_service.placements.exists()

        assert result["assignments_created"] == 3
        assert result["placements_created"] == 3
        assert result["open_services_created"] == 1

    def test_example_file_has_exactly_the_import_columns(self):
        header = next(load_workbook(EXAMPLE_XLSX, read_only=True).active.iter_rows(values_only=True))
        assert sorted(header) == sorted((*ASSIGNMENT_IMPORT_COLUMNS, *OPTIONAL_IMPORT_COLUMNS))
        # The ids sit together, so the Wies-id is found where the project-id is.
        assert header.index(COL_WIES_ID) + 1 == header.index(PROJECT_ID)


class FormatTest(ImportTestCase):
    def test_follow_up_rows_join_the_first_rows_opdracht(self):
        content = _csv(
            {},
            _later_row(
                **{
                    "Consultant - Rol": "Designer",
                    "Consultant - Voornaam": "Dina",
                    "Consultant - Achternaam": "D",
                    "Consultant - email": "dina@rijksoverheid.nl",
                }
            ),
        )

        result = self.run_import(content)

        assert result["success"] is True, result["errors"]
        assignment = Assignment.objects.get()
        assert assignment.start_date.isoformat() == "2026-01-01"
        assert set(Placement.objects.values_list("colleague__email", flat=True)) == {
            "carl@rijksoverheid.nl",
            "dina@rijksoverheid.nl",
        }

    def test_date_and_number_cells(self):
        """Excel turns typed dates into date cells and ids into numbers; both read as typed."""
        values = DEFAULT_ROW | {
            "Opdracht - startdatum": dt.datetime(2026, 1, 1),  # noqa: DTZ001 (naive datetime) — an Excel cell has no zone
            "Opdracht - einddatum": dt.date(2026, 12, 31),
            PROJECT_ID: 7,
            PLACEMENT_ID: 10231.0,
        }

        result = self.run_import(
            _xlsx([list(ASSIGNMENT_IMPORT_COLUMNS), [values[c] for c in ASSIGNMENT_IMPORT_COLUMNS]])
        )

        assert result["success"] is True, result["errors"]
        assignment = Assignment.objects.get()
        assert (assignment.start_date, assignment.end_date) == (dt.date(2026, 1, 1), dt.date(2026, 12, 31))
        assert assignment.source_id == "7"
        assert Placement.objects.get().source_id == "10231"

    def test_only_the_first_sheet_is_read(self):
        workbook = load_workbook(BytesIO(_xlsx(_csv({}))))
        workbook.create_sheet("Notities").append(["Iets anders"])
        out = BytesIO()
        workbook.save(out)

        result = self.run_import(out.getvalue())

        assert result["success"] is True, result["errors"]

    def test_headers_match_case_insensitively(self):
        content = _csv({}).replace("Consultant - Rol", "consultant - rol").replace("Opdracht - naam", "OPDRACHT - NAAM")

        result = self.run_import(content)

        assert result["success"] is True, result["errors"]

    def test_missing_project_id_column_is_refused(self):
        """An older file has no project-id: imported, every plaatsing would become an opdracht of its own."""
        content = _csv({}).replace(PROJECT_ID, "Iets anders")

        result = self.run_import(content)

        assert result["imported"] is False
        assert PROJECT_ID in result["errors"][0]

    def test_missing_column_names_it(self):
        content = _csv({}).replace("Consultant - Onderdeel", "Iets anders")

        result = self.run_import(content)

        assert result["imported"] is False
        assert "Consultant - Onderdeel" in result["errors"][0]
        assert not Assignment.objects.exists()

    def test_sheet_without_our_header_names_the_columns(self):
        result = self.run_import("geen-kolomnamen-van-wies")

        assert result["success"] is False
        assert result["errors"][0].startswith("Het Excel-bestand mist kolommen:")

    def test_empty_sheet_is_a_graceful_error(self):
        result = self.run_import(_xlsx([]))

        assert result["imported"] is False
        assert result["errors"] == ["Het Excel-bestand is leeg of heeft geen kolomnamen."]

    def test_no_workbook_is_a_graceful_error(self):
        for content in (b"", b"geen excel", _csv({}).encode()):
            result = self.run_import(content)

            assert result["imported"] is False
            assert result["errors"] == ["Het bestand is geen geldig Excel-bestand (.xlsx)."]

    @patch("wies.core.services.placements.MAX_IMPORT_ROWS", 2)
    def test_too_many_rows_is_refused(self):
        result = self.run_import(_csv({}, {}, {}))

        assert result["imported"] is False
        assert result["errors"] == ["Het Excel-bestand heeft meer dan 2 rijen."]
        assert not Assignment.objects.exists()

    @patch("wies.core.services.placements.MAX_IMPORT_ROWS", 2)
    def test_trailing_empty_rows_do_not_count(self):
        result = self.run_import(_csv({}, {}) + EMPTY_ROW * 5)

        assert result["success"] is True, result["errors"]

    def test_empty_rows_are_ignored(self):
        content = _csv({}) + EMPTY_ROW

        result = self.run_import(content)

        assert result["success"] is True, result["errors"]

    def test_suborganization_lands_on_new_users_colleague(self):
        self.run_import(
            _csv({"Business manager - onderdeel": "rijks ict gilde", "Consultant - Onderdeel": "I-Interim Rijk"})
        )

        assert Colleague.objects.get(email="bea@rijksoverheid.nl").suborganization.name == "Rijks ICT Gilde"
        assert Colleague.objects.get(email="carl@rijksoverheid.nl").suborganization.name == "I-Interim Rijk"

    def test_same_consultant_twice_in_one_role_under_two_ids_is_placed_twice(self):
        """The plaatsing-id is the identity: two ids are two plaatsingen, whoever sits on them."""
        result = self.run_import(
            _csv({}, _later_row(**{k: DEFAULT_ROW[k] for k in ASSIGNMENT_IMPORT_COLUMNS if k.startswith("Consultant")}))
        )

        assert result["success"] is True, result["errors"]
        assert Placement.objects.count() == 2
        assert set(Placement.objects.values_list("source_id", flat=True)) == {"P1", "P2"}

    def test_two_open_rows_with_the_same_role_are_two_requests(self):
        result = self.run_import(_csv(NO_CONSULTANT, _later_row(**{"Consultant - Rol": "Developer"})))

        assert result["success"] is True, result["errors"]
        assert Service.objects.filter(placements__isnull=True).count() == 2

    def test_new_role_is_created(self):
        self.run_import(_csv({"Consultant - Rol": "Nieuwe rol"}))

        assert Skill.objects.filter(name="Nieuwe rol").exists()


class OrganizationUrlTest(ImportTestCase):
    def test_url_without_trailing_slash_matches(self):
        assert organization_for_url(BZK_URL) == self.bzk

    def test_url_with_trailing_slash_matches(self):
        assert organization_for_url(BZK_URL + "/") == self.bzk

    def test_url_with_another_slug_matches_on_system_id(self):
        assert organization_for_url("https://organisaties.overheid.nl/9632/Ministerie_van_BZK") == self.bzk

    def test_org_without_system_id_matches_on_source_url(self):
        org = OrganizationUnit.objects.create(name="Los", source_url="https://organisaties.overheid.nl/777/Los/")

        assert organization_for_url("https://organisaties.overheid.nl/777/Los") == org

    def test_unknown_url_matches_nothing(self):
        assert organization_for_url("https://organisaties.overheid.nl/99999/Bestaat_niet") is None

    def test_import_links_clients_without_trailing_slash(self):
        result = self.run_import(_csv({"Opdrachtgever 1 URL": BZK_URL, "Opdrachtgever 2 URL": AZ_URL}))

        assert result["success"] is True, result["errors"]
        assert set(AssignmentOrganizationUnit.objects.values_list("organization", "role")) == {
            (self.bzk.id, "PRIMARY"),
            (self.az.id, "INVOLVED"),
        }


class SyncTest(ImportTestCase):
    """A re-upload updates what the plaatsing-ids name, creates new ids and deletes ids that are gone."""

    def snapshot(self):
        return {
            "assignments": set(Assignment.objects.values_list("public_id", flat=True)),
            "services": set(Service.objects.values_list("public_id", flat=True)),
            "placements": set(Placement.objects.values_list("public_id", flat=True)),
        }

    def test_unchanged_reupload_writes_nothing(self):
        content = _csv(
            {"Opdrachtgever 1 URL": BZK_URL, "Opdrachtgever 2 URL": AZ_URL},
            _later_row(**{"Consultant - Rol": "Designer"}),
        )
        self.run_import(content)
        before = self.snapshot()
        events = Event.objects.count()

        result = self.run_import(content)

        assert result["success"] is True, result["errors"]
        assert self.snapshot() == before
        assert Event.objects.count() == events
        for key, count in result.items():
            if key.endswith(("_created", "_updated", "_deleted")):
                assert count == 0, key

    def test_changed_opdracht_details_update_the_same_opdracht(self):
        self.run_import(_csv({"Opdrachtgever 1 URL": BZK_URL}))
        assignment = Assignment.objects.get()

        result = self.run_import(
            _csv(
                {
                    "Opdracht - naam": "Nieuwe naam",
                    PROJECT_ID: "Wies",
                    "Opdracht - omschrijving": "Nieuwe beschrijving",
                    "Opdracht - einddatum": "30-06-2027",
                    "Opdrachtgever 1 URL": AZ_URL,
                    "Business manager - email": "bert@rijksoverheid.nl",
                    "Business manager - voornaam": "Bert",
                }
            )
        )

        assert result["assignments_updated"] == 1
        assert result["assignments_created"] == result["assignments_deleted"] == 0
        assignment.refresh_from_db()
        assert (assignment.name, assignment.extra_info) == ("Nieuwe naam", "Nieuwe beschrijving")
        assert assignment.end_date.isoformat() == "2027-06-30"
        assert assignment.owner.email == "bert@rijksoverheid.nl"
        assert list(assignment.organization_relations.values_list("organization", "role")) == [(self.az.id, "PRIMARY")]
        changed = set(
            Event.objects.filter(object_id=assignment.id, action="update").values_list("context__field_name", flat=True)
        )
        assert changed == {"name", "extra_info", "end_date", "owner", "organizations"}

    def test_renamed_opdracht_keeps_its_identity(self):
        self.run_import(_csv({"Opdracht - naam": "Oud"}))
        before = self.snapshot()

        result = self.run_import(_csv({"Opdracht - naam": "Nieuw", PROJECT_ID: "Oud"}))

        assert result["assignments_updated"] == 1
        assert self.snapshot() == before
        assert Assignment.objects.get().name == "Nieuw"

    def test_edits_in_wies_outlive_an_unchanged_upload(self):
        self.run_import(_csv({}))
        Assignment.objects.update(name="Wies 2.0", extra_info="Aangevuld door de consultant")

        result = self.run_import(_csv({PROJECT_ID: "Wies"}))

        assert result["success"] is True, result["errors"]
        assignment = Assignment.objects.get()
        assert (assignment.name, assignment.extra_info) == ("Wies 2.0", "Aangevuld door de consultant")

    def test_only_the_text_changed_in_wies_stays(self):
        self.run_import(_csv({}))
        Assignment.objects.update(extra_info="Aangevuld door de consultant")

        self.run_import(_csv({"Opdracht - naam": "Nieuwe naam", PROJECT_ID: "Wies"}))

        assignment = Assignment.objects.get()
        assert (assignment.name, assignment.extra_info) == ("Nieuwe naam", "Aangevuld door de consultant")
        assert (assignment.source_name, assignment.source_description) == ("Nieuwe naam", "Consultantportaal")

    def test_a_change_in_otys_wins_over_an_edit_in_wies(self):
        """So a Business Manager corrects a text in OTYS, where they keep the opdracht."""
        self.run_import(_csv({}))
        Assignment.objects.update(name="Fout", extra_info="Ook fout")

        self.run_import(_csv({PROJECT_ID: "Wies", "Opdracht - omschrijving": "Verbeterd"}))

        assignment = Assignment.objects.get()
        assert (assignment.name, assignment.extra_info) == ("Fout", "Verbeterd")

    def test_an_empty_cell_clears_an_unchanged_description(self):
        self.run_import(_csv({}))

        self.run_import(_csv({"Opdracht - omschrijving": ""}))

        assert Assignment.objects.get().extra_info == ""

    def test_a_description_filled_in_wies_outlives_an_empty_cell(self):
        self.run_import(_csv({"Opdracht - omschrijving": ""}))
        Assignment.objects.update(extra_info="Door de consultant")

        self.run_import(_csv({"Opdracht - omschrijving": ""}))

        assert Assignment.objects.get().extra_info == "Door de consultant"

    def test_a_text_set_back_to_what_otys_gives_follows_otys_again(self):
        self.run_import(_csv({}))
        Assignment.objects.update(extra_info="Aangevuld door de consultant")
        self.run_import(_csv({"Opdracht - omschrijving": "Anders"}))
        Assignment.objects.update(extra_info="Anders")

        self.run_import(_csv({"Opdracht - omschrijving": "Nog anders"}))

        assert Assignment.objects.get().extra_info == "Nog anders"

    def test_changed_role_and_consultant_update_the_same_records(self):
        self.run_import(_csv({}))
        before = self.snapshot()

        result = self.run_import(
            _csv(
                {
                    "Consultant - Rol": "Architect",
                    "Consultant - email": "dina@rijksoverheid.nl",
                    "Consultant - Voornaam": "Dina",
                }
            )
        )

        assert result["placements_updated"] == 1
        assert self.snapshot() == before
        placement = Placement.objects.get()
        assert placement.colleague.email == "dina@rijksoverheid.nl"
        assert placement.service.skill.name == "Architect"

    def test_new_id_is_created_and_missing_id_deleted(self):
        self.run_import(_csv({PLACEMENT_ID: "A"}, {PLACEMENT_ID: "B"}))

        result = self.run_import(_csv({PLACEMENT_ID: "A"}, {PLACEMENT_ID: "C"}))

        assert result["placements_created"] == 1
        assert result["placements_deleted"] == 1
        assert set(Placement.objects.values_list("source_id", flat=True)) == {"A", "C"}
        assert Assignment.objects.count() == 1

    def test_opdracht_without_plaatsingen_in_the_file_is_deleted(self):
        self.run_import(_csv({"Opdracht - naam": "Blijft"}, {"Opdracht - naam": "Weg"}))
        gone = Assignment.objects.get(name="Weg")

        result = self.run_import(_csv({"Opdracht - naam": "Blijft"}))

        assert result["assignments_deleted"] == 1
        assert result["placements_deleted"] == 1
        assert list(Assignment.objects.values_list("name", flat=True)) == ["Blijft"]
        assert Event.objects.filter(object_id=gone.id, action="delete").exists()

    def test_plaatsing_moves_to_another_opdracht(self):
        self.run_import(_csv({"Opdracht - naam": "A", PLACEMENT_ID: "1"}, {"Opdracht - naam": "B", PLACEMENT_ID: "2"}))
        placement = Placement.objects.get(source_id="2")

        self.run_import(_csv({"Opdracht - naam": "A", PLACEMENT_ID: "1"}, {"Opdracht - naam": "A", PLACEMENT_ID: "2"}))

        placement.refresh_from_db()
        assert placement.service.assignment.name == "A"
        assert list(Assignment.objects.values_list("name", flat=True)) == ["A"]

    def test_taken_stay_with_the_same_consultant(self):
        self.run_import(_csv({}))
        Service.objects.update(description="Mijn taken")

        self.run_import(_csv({}))

        assert Service.objects.get().description == "Mijn taken"

    def test_taken_leave_with_the_consultant(self):
        """Not on to whoever follows on the plaatsing-id: they are the consultant's own words."""
        self.run_import(_csv({}))
        Service.objects.update(description="Taken van Carl")

        self.run_import(_csv({"Consultant - email": "dina@rijksoverheid.nl", "Consultant - Voornaam": "Dina"}))

        assert Service.objects.get().description == ""

    def test_taken_leave_when_the_plaatsing_becomes_an_aanvraag(self):
        self.run_import(_csv({}))
        Service.objects.update(description="Taken van Carl")

        self.run_import(_csv(NO_CONSULTANT))

        assert Service.objects.get().description == ""

    def test_taken_follow_the_consultant_to_a_new_plaatsing_id(self):
        self.run_import(_csv({PLACEMENT_ID: "A"}))
        Service.objects.update(description="Mijn taken")

        self.run_import(_csv({PLACEMENT_ID: "B"}))

        service = Service.objects.get()
        assert (service.source_id, service.description) == ("B", "Mijn taken")

    def test_taken_of_a_dropped_plaatsing_go_to_no_one_else(self):
        self.run_import(_csv({PLACEMENT_ID: "A"}))
        Service.objects.update(description="Taken van Carl")

        self.run_import(_csv({PLACEMENT_ID: "B", "Consultant - email": "dina@rijksoverheid.nl"}))

        assert Service.objects.get().description == ""

    def test_open_request_gets_a_consultant_and_back(self):
        self.run_import(_csv(NO_CONSULTANT))
        service = Service.objects.get()

        result = self.run_import(_csv({}))

        assert result["placements_updated"] == 1
        assert Service.objects.get() == service
        assert service.placements.get().colleague.email == "carl@rijksoverheid.nl"

        result = self.run_import(_csv(NO_CONSULTANT))

        assert result["open_services_updated"] == 1
        assert Service.objects.get() == service
        assert not Placement.objects.exists()

    def test_reupload_keeps_wies_opdrachten(self):
        Assignment.objects.create(name="Handmatig", source="wies")

        self.run_import(_csv({}))
        self.run_import(_csv({}))

        assert Assignment.objects.filter(name="Handmatig", source="wies").exists()
        assert Assignment.objects.filter(source=IMPORT_SOURCE).count() == 1

    def test_reupload_keeps_users_and_colleagues(self):
        self.run_import(_csv({}))

        self.run_import(
            _csv(
                {
                    "Business manager - email": "",
                    "Business manager - voornaam": "",
                    "Business manager - achternaam": "",
                    "Consultant - email": "",
                    "Consultant - Voornaam": "",
                    "Consultant - Achternaam": "",
                }
            )
        )

        assert User.objects.filter(email="carl@rijksoverheid.nl").exists()
        assert User.objects.filter(email="bea@rijksoverheid.nl").exists()
        assert Colleague.objects.filter(email="carl@rijksoverheid.nl").exists()

    def test_imported_opdracht_is_read_only(self):
        self.run_import(_csv({}))
        assignment = Assignment.objects.get()
        owner = User.objects.get(email="bea@rijksoverheid.nl")
        Group.objects.get_or_create(name=ROLE_BUSINESS_MANAGER)[0].user_set.add(owner, self.creator)

        assert not has_permission(Verb.UPDATE, assignment, owner)
        assert not has_permission(Verb.UPDATE, assignment, self.creator)


class EditImportedOpdrachtTest(ImportTestCase):
    """Through the edit views: the placed consultant keeps their own texts up on an
    opdracht from OTYS, the Business Manager changes it in OTYS."""

    def setUp(self):
        super().setUp()
        self.run_import(_csv({}))
        self.assignment = Assignment.objects.get()
        self.placement = Placement.objects.get()
        self.consultant = self.placement.colleague.user

    def _edit_opdracht(self, user, data):
        self.client.force_login(user)
        return self.client.post(reverse("assignment-edit", args=[self.assignment.public_id]), data)

    def test_consultant_changes_name_and_description(self):
        response = self._edit_opdracht(self.consultant, {"name": "Wies 2.0", "extra_info": "Eigen woorden"})

        assert response.status_code == 204
        self.assignment.refresh_from_db()
        assert (self.assignment.name, self.assignment.extra_info) == ("Wies 2.0", "Eigen woorden")

    def test_its_business_manager_changes_name_and_description(self):
        owner = grant_business_manager(self.assignment.owner.user)

        response = self._edit_opdracht(owner, {"name": "Wies 2.0", "extra_info": "Eigen woorden"})

        assert response.status_code == 204
        self.assignment.refresh_from_db()
        assert (self.assignment.name, self.assignment.extra_info) == ("Wies 2.0", "Eigen woorden")

    def test_its_business_manager_gets_taken_wijzigen_on_a_member_row(self):
        self.client.force_login(grant_business_manager(self.assignment.owner.user))

        body = self.client.get(
            reverse("home"),
            {"opdracht": self.assignment.public_id},
            headers={"HX-Request": "true", "HX-Target": "side-panel-content"},
        ).content.decode()

        assert 'text="Taken wijzigen"' in body
        assert "Teamlid wijzigen" not in body

    def test_its_business_manager_saves_only_the_taken(self):
        self.client.force_login(grant_business_manager(self.assignment.owner.user))
        sheet = self.client.get(
            reverse("home"),
            {"opdracht": self.assignment.public_id, "bewerken": self.placement.service.public_id},
            headers={"HX-Request": "true", "HX-Target": "side-panel-content"},
        )

        response = self.client.post(
            reverse("placement-edit", args=[self.placement.public_id]) + "?veld=skill",
            {"description": "Door de BM", "skill": str(Skill.objects.create(name="Architect").public_id)},
        )

        self.assertContains(sheet, "Taken wijzigen")
        assert response.status_code == 204
        service = Service.objects.get()
        assert (service.description, service.skill.name) == ("Door de BM", "Developer")

    def test_another_business_manager_is_refused(self):
        response = self._edit_opdracht(self.creator, {"name": "Wies 2.0", "extra_info": "Eigen woorden"})

        assert response.status_code == 403
        self.assignment.refresh_from_db()
        assert self.assignment.name == "Wies"

    def test_saving_only_the_name_leaves_the_description_to_the_upload(self):
        self._edit_opdracht(self.consultant, {"name": "Wies 2.0", "extra_info": "Consultantportaal"})

        self.run_import(_csv({PROJECT_ID: "Wies", "Opdracht - omschrijving": "Nieuw uit OTYS"}))

        self.assignment.refresh_from_db()
        assert (self.assignment.name, self.assignment.extra_info) == ("Wies 2.0", "Nieuw uit OTYS")

    def test_consultant_saves_only_the_taken(self):
        other_skill = Skill.objects.create(name="Architect")
        self.client.force_login(self.consultant)

        response = self.client.post(
            reverse("placement-edit", args=[self.placement.public_id]) + "?veld=skill",
            {"description": "Mijn taken", "skill": str(other_skill.public_id), "hours_per_week": "40"},
        )

        assert response.status_code == 204
        service = Service.objects.get()
        assert service.description == "Mijn taken"
        assert service.skill.name == "Developer"
        assert service.hours_per_week is None


class UserTest(ImportTestCase):
    def test_users_are_made_without_a_role(self):
        result = self.run_import(_csv({}))

        assert result["users_created"] == 2
        for email in ("bea@rijksoverheid.nl", "carl@rijksoverheid.nl"):
            user = User.objects.get(email=email)
            assert not user.groups.exists()
            assert user.colleague.email == email

        assert User.objects.get(email="carl@rijksoverheid.nl").first_name == "Carl"
        assert Assignment.objects.get().owner == User.objects.get(email="bea@rijksoverheid.nl").colleague

    def test_existing_user_is_left_as_is(self):
        existing = User.objects.create_user(email="carl@rijksoverheid.nl", first_name="Karel", last_name="Bestaand")
        colleague = Colleague.objects.create(user=existing, name="Karel Bestaand", email=existing.email, source="wies")

        result = self.run_import(
            _csv({"Consultant - email": "CARL@rijksoverheid.nl", "Consultant - Onderdeel": "Rijksconsultants"})
        )

        assert result["users_created"] == 1  # Only the business manager is new.
        existing.refresh_from_db()
        colleague.refresh_from_db()
        assert existing.first_name == "Karel"
        assert not existing.groups.exists()
        assert colleague.suborganization is None
        assert Placement.objects.get().colleague == colleague

    def test_existing_unlinked_colleague_is_linked(self):
        colleague = Colleague.objects.create(name="Carl", email="carl@rijksoverheid.nl", source="wies")

        self.run_import(_csv({}))

        colleague.refresh_from_db()
        assert colleague.user.email == "carl@rijksoverheid.nl"
        assert Colleague.objects.filter(email__iexact="carl@rijksoverheid.nl").count() == 1

    def test_person_in_two_rows_gets_one_user(self):
        self.run_import(
            _csv(
                {},
                {
                    "Opdracht - naam": "Ander",
                    "Consultant - email": "bea@rijksoverheid.nl",
                    "Consultant - Voornaam": "Bea",
                    "Consultant - Achternaam": "Manager",
                },
            )
        )

        assert User.objects.filter(email="bea@rijksoverheid.nl").count() == 1


@override_settings(STAFF_EMAILS=["carl@rijksoverheid.nl"])
class StaffAddressTest(ImportTestCase):
    """Only an Applicatiebeheerder may create an account on a STAFF_EMAILS address; linking one is fine."""

    def test_existing_account_on_a_staff_address_is_linked(self):
        existing = User.objects.create_user(email="carl@rijksoverheid.nl", first_name="Carl", last_name="Beheer")
        colleague = Colleague.objects.create(user=existing, name="Carl Beheer", email=existing.email, source="wies")

        result = self.run_import(_csv({}))

        assert result["success"] is True, result["errors"]
        assert Placement.objects.get().colleague == colleague
        assert [user["email"] for user in result["new_users"]] == ["bea@rijksoverheid.nl"]

    def test_no_account_on_a_staff_address_skips_the_opdracht(self):
        result = self.run_import(_csv({}))

        assert result["imported"] is False
        assert result["errors"] == [
            "Rij 2: alleen een applicatiebeheerder mag een gebruiker toevoegen op 'carl@rijksoverheid.nl'"
        ]
        assert not User.objects.filter(email="carl@rijksoverheid.nl").exists()


class NewUsersTest(ImportTestCase):
    """The result names the accounts it made: a typo in an address makes one no later upload removes."""

    def test_new_users_are_named_with_their_address(self):
        result = self.run_import(_csv({}))

        assert result["new_users"] == [
            {"name": "Bea Manager", "email": "bea@rijksoverheid.nl"},
            {"name": "Carl Consultant", "email": "carl@rijksoverheid.nl"},
        ]

    def test_existing_users_and_a_reupload_name_nobody(self):
        User.objects.create_user(email="carl@rijksoverheid.nl", first_name="Carl", last_name="Consultant")

        first = self.run_import(_csv({}))
        again = self.run_import(_csv({}))

        assert [user["email"] for user in first["new_users"]] == ["bea@rijksoverheid.nl"]
        assert again["new_users"] == []


class ErrorTest(ImportTestCase):
    def assert_skipped(self, row, message):
        result = self.run_import(_csv({"Opdracht - naam": "Goed"}, {"Opdracht - naam": "Fout"} | row))

        assert result["success"] is False
        assert result["imported"] is True
        assert list(Assignment.objects.values_list("name", flat=True)) == ["Goed"]
        assert any(error.startswith("Rij 3:") and message in error for error in result["errors"]), result["errors"]
        return result

    def test_invalid_date(self):
        self.assert_skipped({"Opdracht - startdatum": "2026-01-01"}, "DD-MM-JJJJ")

    def test_impossible_date(self):
        self.assert_skipped({"Opdracht - einddatum": "31-02-2026"}, "einddatum")

    def test_unknown_url(self):
        self.assert_skipped(
            {"Opdrachtgever 1 URL": "https://organisaties.overheid.nl/99999/Niets"}, "onbekende opdrachtgever"
        )

    def test_excluded_organization(self):
        OrganizationUnit.objects.create(
            name="Algemene Inlichtingen- en Veiligheidsdienst",
            abbreviations=["AIVD"],
            system_id="9633",
            source_url=AIVD_URL + "/",
        )

        self.assert_skipped({"Opdrachtgever 2 URL": AIVD_URL}, "kan niet als opdrachtgever")

    def test_invalid_email(self):
        self.assert_skipped({"Consultant - email": "geen-adres"}, "ongeldig e-mailadres")

    @override_settings(ALLOWED_EMAIL_DOMAINS=["@rijksoverheid.nl"])
    def test_disallowed_email_domain(self):
        self.assert_skipped({"Business manager - email": "bea@example.com"}, "geen overheidsadres")
        assert not User.objects.filter(email="bea@example.com").exists()

    def test_email_without_name(self):
        self.assert_skipped({"Consultant - Voornaam": ""}, "voornaam en achternaam")

    def test_name_without_email(self):
        self.assert_skipped({"Consultant - email": ""}, "e-mailadres van de consultant ontbreekt")

    def test_unknown_suborganization(self):
        self.assert_skipped({"Consultant - Onderdeel": "Onbekend Onderdeel"}, "onbekend onderdeel")

    def test_role_too_long(self):
        self.assert_skipped({"Consultant - Rol": "x" * 31}, "langer dan 30")

    def test_end_date_before_start_date(self):
        self.assert_skipped(
            {"Opdracht - startdatum": "31-12-2026", "Opdracht - einddatum": "01-01-2026"},
            "einddatum ligt voor de startdatum",
        )

    def test_end_date_on_start_date_is_fine(self):
        result = self.run_import(_csv({"Opdracht - startdatum": "01-01-2026", "Opdracht - einddatum": "01-01-2026"}))

        assert result["success"] is True, result["errors"]

    def test_opdracht_name_too_long(self):
        self.assert_skipped({"Opdracht - naam": "F" * 201}, "opdrachtnaam is langer dan 200")

    def test_email_too_long(self):
        long_email = "carl@" + ".".join(["x" * 60] * 4) + ".rijksoverheid.nl"
        self.assert_skipped({"Consultant - email": long_email}, "e-mailadres van de consultant is langer dan 254")

    def test_first_name_too_long(self):
        self.assert_skipped({"Business manager - voornaam": "x" * 151}, "voornaam van de business manager is langer")

    def test_last_name_too_long(self):
        self.assert_skipped({"Consultant - Achternaam": "x" * 151}, "achternaam van de consultant is langer")

    def test_full_name_too_long(self):
        self.assert_skipped(
            {"Consultant - Voornaam": "x" * 100, "Consultant - Achternaam": "y" * 100}, "samen langer dan 199"
        )

    def test_second_primary_client_in_one_opdracht_takes_the_first(self):
        result = self.run_import(
            _csv(
                {"Opdrachtgever 1 URL": BZK_URL},
                {"Opdrachtgever 1 URL": AZ_URL},
            )
        )

        assert result["success"] is True, result["errors"]
        relations = Assignment.objects.get().organization_relations
        assert list(relations.filter(role="PRIMARY").values_list("organization", flat=True)) == [self.bzk.id]
        assert result["warnings"] == ["Rij 3: een andere 'Opdrachtgever 1 URL' dan rij 2; die van rij 2 is gebruikt"]

    def test_same_primary_client_on_two_rows_is_fine(self):
        result = self.run_import(_csv({"Opdrachtgever 1 URL": BZK_URL}, {"Opdrachtgever 1 URL": BZK_URL + "/"}))

        assert result["success"] is True, result["errors"]

    def test_missing_name(self):
        result = self.run_import(_csv({"Opdracht - naam": ""}))

        assert "opdrachtnaam ontbreekt" in result["errors"][0]
        assert not Assignment.objects.exists()

    def test_good_row_of_a_faulty_opdracht_is_skipped_too(self):
        bad_follow_up = _later_row(
            **{
                "Opdracht - naam": "Fout",
                "Consultant - Rol": "Developer",
                "Consultant - email": "geen-adres",
                "Consultant - Voornaam": "X",
                "Consultant - Achternaam": "Y",
            }
        )
        result = self.run_import(_csv({"Opdracht - naam": "Fout"}, bad_follow_up))

        assert not Assignment.objects.exists()
        assert [row[ERROR_COLUMN] for row in result["annotated_rows"]] == [
            "opdracht overgeslagen: fout in rij 3",
            "ongeldig e-mailadres 'geen-adres' bij de consultant",
        ]
        assert result["errors"] == ["Rij 3: ongeldig e-mailadres 'geen-adres' bij de consultant"]

    def test_annotated_rows_are_the_whole_file_in_order(self):
        result = self.run_import(
            _csv({"Opdracht - naam": "Goed"})
            + EMPTY_ROW  # An empty row between keeps its place too.
            + _csv(
                {"Opdracht - naam": "Fout", "Opdracht - startdatum": "nooit", PLACEMENT_ID: "P2"},
                {"Opdracht - naam": "Ook goed", PLACEMENT_ID: "P3"},
            ).split("\n", 1)[1]
        )

        rows = result["annotated_rows"]
        assert [row["Opdracht - naam"] for row in rows] == ["Goed", "", "Fout", "Ook goed"]
        assert [row[ERROR_COLUMN] for row in rows] == ["", "", "ongeldige startdatum 'nooit', gebruik DD-MM-JJJJ", ""]
        # "Rij 4" is the fourth row of the sheet, header included.
        assert result["errors"] == ["Rij 4: ongeldige startdatum 'nooit', gebruik DD-MM-JJJJ"]

    def test_errors_are_listed_in_row_order(self):
        result = self.run_import(
            _csv(
                {"Opdracht - naam": "A"},
                {"Opdracht - naam": "B", "Opdracht - startdatum": "nooit"},
                {"Opdracht - naam": "A", "Opdracht - einddatum": "nooit"},
            )
        )

        assert [error.split(":")[0] for error in result["errors"]] == ["Rij 3", "Rij 4"]

    def test_no_annotated_rows_without_errors(self):
        assert self.run_import(_csv({}))["annotated_rows"] == []

    def test_faulty_opdracht_makes_no_users(self):
        self.assert_skipped(
            {"Consultant - email": "fout@rijksoverheid.nl", "Opdracht - startdatum": "nooit"}, "startdatum"
        )

        assert not User.objects.filter(email="fout@rijksoverheid.nl").exists()

    def test_missing_placement_id(self):
        self.assert_skipped({PLACEMENT_ID: ""}, "plaatsing-id ontbreekt")

    def test_missing_role(self):
        self.assert_skipped({"Consultant - Rol": ""}, "de rol ontbreekt")

    def test_missing_role_on_a_row_without_consultant(self):
        self.assert_skipped({"Consultant - Rol": "", **NO_CONSULTANT}, "de rol ontbreekt")

    def test_missing_placement_id_on_an_open_request(self):
        self.assert_skipped({PLACEMENT_ID: "", **NO_CONSULTANT}, "plaatsing-id ontbreekt")

    def test_duplicate_placement_id_skips_both_opdrachten(self):
        result = self.run_import(
            _csv(
                {"Opdracht - naam": "Goed"},
                {"Opdracht - naam": "A", PLACEMENT_ID: "dubbel"},
                {"Opdracht - naam": "B", PLACEMENT_ID: "dubbel"},
            )
        )

        assert list(Assignment.objects.values_list("name", flat=True)) == ["Goed"]
        assert result["errors"] == [
            "Rij 3: plaatsing-id 'dubbel' staat ook op rij 4",
            "Rij 4: plaatsing-id 'dubbel' staat ook op rij 3",
        ]

    def test_no_valid_opdracht_changes_nothing(self):
        """A systematic error in every opdracht must not wipe the earlier import."""
        self.run_import(_csv({"Opdracht - naam": "A"}, {"Opdracht - naam": "B"}))
        before = set(Assignment.objects.values_list("public_id", flat=True))

        result = self.run_import(
            _csv(
                {"Opdracht - naam": "A", "Opdracht - startdatum": "nooit"},
                {"Opdracht - naam": "B", "Consultant - Onderdeel": "Onbekend"},
            )
        )

        assert result["imported"] is False
        assert len(result["errors"]) == 2
        assert [row[ERROR_COLUMN] != "" for row in result["annotated_rows"]] == [True, True]
        assert set(Assignment.objects.values_list("public_id", flat=True)) == before

    def test_file_without_rows_is_refused_and_changes_nothing(self):
        self.run_import(_csv({}))

        for content in (_csv(), _csv() + EMPTY_ROW):
            result = self.run_import(content)

            assert result["imported"] is False
            assert result["errors"] == ["Het bestand bevat geen opdrachten."]
            assert result["annotated_rows"] == []
        assert Assignment.objects.count() == 1

    def test_faulty_opdracht_keeps_its_previous_version(self):
        self.run_import(
            _csv({"Opdracht - naam": "Goed"}, {"Opdracht - naam": "Fout", "Opdracht - omschrijving": "Oud"})
        )

        result = self.run_import(
            _csv(
                {"Opdracht - naam": "Goed"},
                {"Opdracht - naam": "Fout", "Opdracht - omschrijving": "Nieuw", "Opdracht - startdatum": "nooit"},
            )
        )

        assert result["imported"] is True
        assert result["assignments_deleted"] == result["placements_deleted"] == 0
        kept = Assignment.objects.get(name="Fout")
        assert kept.extra_info == "Oud"
        assert kept.services.get().placements.exists()

    def test_faulty_project_keeps_plaatsingen_that_left_the_file(self):
        self.run_import(_csv({PROJECT_ID: "X", PLACEMENT_ID: "1"}))

        result = self.run_import(_csv({PROJECT_ID: "X", PLACEMENT_ID: "2", "Opdracht - startdatum": "nooit"}))

        assert result["imported"] is False
        assert Service.objects.get().source_id == "1"
        result = self.run_import(
            _csv({"Opdracht - naam": "Goed"}, {PROJECT_ID: "X", PLACEMENT_ID: "2", "Opdracht - startdatum": "nooit"})
        )
        assert result["imported"] is True
        assert set(Service.objects.values_list("source_id", flat=True)) == {"1", "P1"}


class ProjectTest(ImportTestCase):
    """Rows sharing a project-id form one opdracht; a row without one is an opdracht of its own."""

    def test_same_name_without_project_id_is_two_opdrachten(self):
        result = self.run_import(_csv({PROJECT_ID: ""}, {PROJECT_ID: ""}))

        assert result["success"] is True, result["errors"]
        assert list(Assignment.objects.values_list("name", flat=True)) == ["Wies", "Wies"]
        assert not Assignment.objects.exclude(source_id="").exists()

    def test_project_rows_with_other_names_form_one_opdracht_named_by_the_first(self):
        result = self.run_import(
            _csv(
                {"Opdracht - naam": "Software Engineer", PROJECT_ID: "X"},
                {"Opdracht - naam": "Software engineer", PROJECT_ID: "X"},
                {"Opdracht - naam": "Architect", PROJECT_ID: "X"},
            )
        )

        assert result["success"] is True, result["errors"]
        assignment = Assignment.objects.get()
        assert assignment.name == "Software Engineer"
        assert assignment.services.count() == 3
        assert result["warnings"] == [
            "Rij 3: een andere 'Opdracht - naam' dan rij 2; die van rij 2 is gebruikt",
            "Rij 4: een andere 'Opdracht - naam' dan rij 2; die van rij 2 is gebruikt",
        ]

    def test_details_may_come_from_a_later_row(self):
        first = _later_row(**{PROJECT_ID: "X", "Opdracht - naam": "", "Consultant - Rol": "Designer"})
        result = self.run_import(_csv(first, {PROJECT_ID: "X", "Opdrachtgever 1 URL": BZK_URL}))

        assert result["success"] is True, result["errors"]
        assignment = Assignment.objects.get()
        assert assignment.name == "Wies"
        assert assignment.extra_info == "Consultantportaal"
        assert assignment.start_date.isoformat() == "2026-01-01"
        assert assignment.owner.email == "bea@rijksoverheid.nl"
        assert assignment.source_id == "X"
        assert assignment.services.count() == 2

    def test_project_without_a_name(self):
        result = self.run_import(
            _csv({PROJECT_ID: "X", "Opdracht - naam": ""}, {PROJECT_ID: "X", "Opdracht - naam": ""})
        )

        assert not Assignment.objects.exists()
        assert result["errors"][0] == "Rij 2: de opdrachtnaam ontbreekt"

    def test_conflicting_business_manager_takes_the_first(self):
        result = self.run_import(
            _csv({PROJECT_ID: "X"}, {PROJECT_ID: "X", "Business manager - email": "bert@rijksoverheid.nl"})
        )

        assert result["success"] is True, result["errors"]
        assert Assignment.objects.get().owner.email == "bea@rijksoverheid.nl"
        assert result["warnings"] == ["Rij 3: een andere 'Business manager' dan rij 2; die van rij 2 is gebruikt"]

    def test_warnings_land_in_their_own_column(self):
        result = self.run_import(
            _csv({PROJECT_ID: "X"}, {PROJECT_ID: "X", "Business manager - email": "bert@rijksoverheid.nl"})
        )

        assert result["annotated_fieldnames"] == [*ASSIGNMENT_IMPORT_COLUMNS, WARNING_COLUMN]
        assert [row[WARNING_COLUMN] for row in result["annotated_rows"]] == [
            "",
            "een andere 'Business manager' dan rij 2; die van rij 2 is gebruikt",
        ]

    def test_a_skipped_project_gives_no_warnings(self):
        result = self.run_import(
            _csv(
                {PROJECT_ID: "X", "Opdracht - naam": "Een"},
                {PROJECT_ID: "X", "Opdracht - naam": "Twee", "Opdracht - startdatum": "31-02-2026"},
                {PROJECT_ID: "G", "Opdracht - naam": "Goed"},
            )
        )

        assert list(Assignment.objects.values_list("name", flat=True)) == ["Goed"]
        assert result["warnings"] == []

    def test_dates_per_row_become_the_period_of_their_plaatsing(self):
        result = self.run_import(
            _csv(
                {PROJECT_ID: "X"},
                {PROJECT_ID: "X", "Opdracht - startdatum": "01-03-2026", "Opdracht - einddatum": "30-06-2027"},
                {PROJECT_ID: "X", "Opdracht - startdatum": "", "Opdracht - einddatum": "", **NO_CONSULTANT},
            )
        )

        assert result["success"] is True, result["errors"]
        assignment = Assignment.objects.get()
        assert (assignment.start_date, assignment.end_date) == (dt.date(2026, 1, 1), dt.date(2027, 6, 30))
        first, second, open_service = Service.objects.order_by("source_id")
        assert (first.start_date, first.end_date) == (dt.date(2026, 1, 1), dt.date(2026, 12, 31))
        assert first.period_source == second.period_source == Service.SERVICE
        assert (second.start_date, second.end_date) == (dt.date(2026, 3, 1), dt.date(2027, 6, 30))
        assert open_service.period_source == Service.ASSIGNMENT
        placement = first.placements.get()
        assert (placement.period_source, placement.start_date) == (Placement.PLACEMENT, dt.date(2026, 1, 1))
        assert placement.end_date == dt.date(2026, 12, 31)

    def test_a_changed_row_period_updates_the_plaatsing(self):
        self.run_import(_csv({PROJECT_ID: "X"}, {PROJECT_ID: "X"}))

        result = self.run_import(_csv({PROJECT_ID: "X"}, {PROJECT_ID: "X", "Opdracht - einddatum": "31-03-2027"}))

        assert result["success"] is True, result["errors"]
        assert Assignment.objects.get().end_date == dt.date(2027, 3, 31)
        placement = Placement.objects.get(source_id="P1")
        assert (placement.period_source, placement.end_date) == (Placement.PLACEMENT, dt.date(2026, 12, 31))
        assert Placement.objects.get(source_id="P2").period_source == Placement.SERVICE

    def test_business_manager_email_case_is_no_conflict(self):
        result = self.run_import(
            _csv({PROJECT_ID: "X"}, {PROJECT_ID: "X", "Business manager - email": "Bea@Rijksoverheid.nl"})
        )

        assert result["success"] is True, result["errors"]

    def test_project_keeps_its_opdracht_when_all_plaatsingen_change(self):
        self.run_import(_csv({PROJECT_ID: "X", PLACEMENT_ID: "1"}))
        assignment = Assignment.objects.get()

        result = self.run_import(_csv({PROJECT_ID: "X", PLACEMENT_ID: "2"}))

        assert result["assignments_created"] == result["assignments_deleted"] == 0
        assert Assignment.objects.get() == assignment
        assert Placement.objects.get().source_id == "2"

    def test_opdracht_from_before_project_ids_keeps_its_identity(self):
        self.run_import(_csv({PROJECT_ID: ""}))
        assignment = Assignment.objects.get()

        result = self.run_import(_csv({PROJECT_ID: "X"}))

        assert result["assignments_created"] == 0
        assignment.refresh_from_db()
        assert Assignment.objects.get() == assignment
        assert assignment.source_id == "X"

    def test_single_plaatsing_joins_a_project(self):
        self.run_import(_csv({PROJECT_ID: "X"}, {PROJECT_ID: "", "Opdracht - naam": "Los"}))
        project = Assignment.objects.get(source_id="X")

        result = self.run_import(_csv({PROJECT_ID: "X"}, {PROJECT_ID: "X"}))

        assert result["assignments_deleted"] == 1
        assert Assignment.objects.get() == project
        assert project.services.count() == 2

    def test_plaatsing_leaving_a_project_does_not_take_its_opdracht(self):
        """The leaving row comes first in the file; the project still keeps its own opdracht."""
        self.run_import(_csv({PROJECT_ID: "X", PLACEMENT_ID: "1"}, {PROJECT_ID: "X", PLACEMENT_ID: "2"}))
        project = Assignment.objects.get()

        self.run_import(
            _csv(
                {PROJECT_ID: "", PLACEMENT_ID: "1", "Opdracht - naam": "Los"},
                {PROJECT_ID: "X", PLACEMENT_ID: "2"},
            )
        )

        assert Assignment.objects.get(source_id="X") == project
        assert Placement.objects.get(source_id="2").service.assignment == project
        assert Assignment.objects.get(source_id="").name == "Los"


def _grant(user, *codenames):
    user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))


class ImportViewTest(ImportTestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("assignment-import")
        Group.objects.get_or_create(name=ROLE_USER_ADMIN)[0].user_set.add(self.creator)
        # The groups carry their permissions only once ``setup_roles`` ran; grant them directly.
        _grant(self.creator, "add_assignment", "add_service", "add_placement", "add_colleague", "add_user")
        self.client.force_login(self.creator)

    def upload(self, content: str | bytes, name="opdrachten.xlsx"):
        """Uploads ``content``: CSV text from ``_csv`` as a workbook, or bytes as they are."""
        if isinstance(content, str):
            content = _xlsx(content)
        return self.client.post(self.url, {"import_file": SimpleUploadedFile(name, content, content_type=XLSX)})

    def test_get_offers_the_three_downloads(self):
        content = self.client.get(self.url).content.decode()

        assert "Opdrachten importeren" in content
        assert "opdracht_import_voorbeeld.xlsx" in content
        assert "opdracht_import_toelichting.html" in content
        assert "opdrachtgevers_koppeltabel.xlsx" in content

    def test_import_asks_for_confirmation(self):
        """An upload updates and deletes earlier imported records, so one click must not do it unasked (WCAG 3.3.4)."""
        content = self.client.get(self.url).content.decode()

        assert 'data-confirm="Weet je zeker dat je dit bestand wilt importeren?' in content
        assert "Dat is niet terug te draaien." in content

    def test_downloads_exist(self):
        static = Path(__file__).resolve().parents[1] / "static"
        for name in (
            "opdracht_import_voorbeeld.xlsx",
            "opdracht_import_toelichting.html",
            "opdrachtgevers_koppeltabel.xlsx",
        ):
            assert (static / name).is_file(), name

    def test_success(self):
        response = self.upload(_csv({}))

        assert "Import geslaagd" in response.content.decode()
        assert Assignment.objects.count() == 1

    def test_unreadable_workbook(self):
        response = self.upload(b"geen excel")

        assert "Het bestand is geen geldig Excel-bestand (.xlsx)." in response.content.decode()

    def test_no_file(self):
        response = self.client.post(self.url, {})

        assert "Geen bestand geüpload" in response.content.decode()

    def test_wrong_file_type(self):
        for name in ("opdrachten.txt", "opdrachten.csv"):
            response = self.upload(_csv({}).encode(), name=name)

            assert "Ongeldig bestandstype. Upload een Excel-bestand (.xlsx)." in response.content.decode()
        assert not Assignment.objects.exists()

    @patch("wies.core.views._common.MAX_UPLOAD_BYTES", 10)
    def test_too_large(self):
        response = self.upload(_csv({}))

        assert "Bestand te groot. Upload een Excel-bestand" in response.content.decode()

    def test_refused_file_is_an_error_on_the_field(self):
        """The message is wired to the file field, so a screen reader reads it there too (WCAG 3.3.1)."""
        content = self.upload(b"niets", name="opdrachten.txt").content.decode()

        assert re.search(r'<nldd-file-field[^>]*\binvalid unmet="error-import_file-1"', content)
        assert re.search(r'<nldd-validation-item id="error-import_file-1">\s*Ongeldig bestandstype', content)
        # Only at the field: in the banner too, a screen reader would read it twice.
        assert content.count("Ongeldig bestandstype") == 1
        assert "Er is niets gewijzigd; de melding staat bij het veld Excel-bestand." in content

    def test_title_and_focus_name_the_outcome(self):
        """After the POST the page looks the same; the title and the focused banner say what happened."""
        failed = self.client.post(self.url, {}).content.decode()
        assert re.search("<title>\\s*Import mislukt\\s+\u2013\\s+Opdrachten importeren", failed)
        assert re.search(r'<nldd-banner variant="critical"[^>]*data-focus-on-load', failed)

        succeeded = self.upload(_csv({})).content.decode()
        assert re.search("<title>\\s*Import geslaagd\\s+\u2013", succeeded)
        assert re.search(r'<nldd-banner variant="success"[^>]*data-focus-on-load', succeeded)
        assert "invalid unmet" not in succeeded

        partial = self.upload(_csv({}, {"Opdracht - naam": "Fout", "Opdracht - startdatum": "nooit"}))
        partial = partial.content.decode()
        assert re.search("<title>\\s*Import gedeeltelijk geslaagd\\s+\u2013", partial)
        assert partial.count("data-focus-on-load") == 1, "only the outcome, not the row errors below it"
        assert "invalid unmet" not in partial, "row errors are no error of the file field"

    def test_get_has_the_plain_title(self):
        content = self.client.get(self.url).content.decode()

        assert re.search(r"<title>\s*Opdrachten importeren", content)
        assert "data-focus-on-load" not in content

    def row_errors_below_banners(self, content, first_error="Rij 3:"):
        """The row errors sit after the last banner, as plain content under their own heading."""
        last_banner = content.rindex("</nldd-banner>")
        assert content.index("<h2>Fouten per rij</h2>") > last_banner
        assert content.index(first_error) > last_banner

    def test_partial_import_keeps_the_row_errors_out_of_the_alert(self):
        """role="alert" reads the whole banner at once: only the summary and the link go in it (WCAG 4.1.3)."""
        content = self.upload(
            _csv(
                {"Opdracht - naam": "Goed"},
                {"Opdracht - naam": "Fout", "Opdracht - startdatum": "nooit"},
                {"Opdracht - naam": "Ook fout", "Opdracht - einddatum": "nooit"},
            )
        ).content.decode()

        self.row_errors_below_banners(content)
        assert "Er zijn 2 fouten gevonden; de opdrachten met een fout zijn overgeslagen." in content
        # The focused banner names the skipped rows: the alert is not read out after a load (WCAG 3.3.1).
        assert re.search(
            r'<nldd-banner variant="warning"[^>]*supporting-text="Er zijn 2 fouten gevonden; '
            r'de opdrachten met een fout zijn overgeslagen\."[^>]*data-focus-on-load',
            content,
        )
        assert "Download je bestand met de meldingen (Excel)" in content

    def test_no_valid_opdracht_is_a_failed_import(self):
        content = self.upload(_csv({"Opdracht - startdatum": "nooit"})).content.decode()

        assert 'variant="warning"' not in content
        assert re.search(r'<nldd-banner variant="critical" text="Import mislukt"[^>]*data-focus-on-load', content)
        assert re.search("<title>\\s*Import mislukt", content)
        assert "Geen enkele opdracht kon worden geïmporteerd: er is 1 fout gevonden. Er is niets gewijzigd." in content
        assert "invalid unmet" not in content, "row errors are no error of the file field"
        assert reverse("assignment-import-errors") in content
        self.row_errors_below_banners(content, first_error="Rij 2:")

    def test_counts_leave_out_zeros_and_use_the_singular(self):
        first = self.upload(_csv({})).content.decode()

        assert "Opdrachten: <strong>1</strong> nieuw</li>" in first
        assert "Aanvragen: niets gewijzigd" in first
        assert "bijgewerkt" not in first
        assert "<strong>1</strong> nieuwe opdrachtrol aangemaakt" in first
        assert "<strong>2</strong> nieuwe gebruikers aangemaakt" in first

        again = self.upload(_csv({})).content.decode()

        assert "Opdrachten: niets gewijzigd" in again
        assert "nieuwe gebruiker" not in again
        assert "rolnaam" not in again

    def test_differences_within_a_project_point_to_the_download(self):
        """The differences go in a column of the download, not in a list: a big file can have many."""
        content = self.upload(_csv({}, {"Opdracht - omschrijving": "Anders"})).content.decode()

        assert "Import geslaagd" in content
        assert "<strong>1</strong> verschil binnen een project (zie hieronder)" in content
        assert "<h2>Verschillen binnen een project</h2>" in content
        assert reverse("assignment-import-errors") in content
        download = self.client.get(reverse("assignment-import-errors"))
        header, *rows = load_workbook(BytesIO(download.content)).active.iter_rows(values_only=True)
        assert header == (*ASSIGNMENT_IMPORT_COLUMNS, WARNING_COLUMN)
        assert rows[1][-1] == "een andere 'Opdracht - omschrijving' dan rij 2; die van rij 2 is gebruikt"

    def test_new_users_are_listed_below_the_banner(self):
        content = self.upload(_csv({})).content.decode()

        heading = content.index("<h2>Nieuwe gebruikers</h2>")
        assert heading > content.rindex("</nldd-banner>")
        assert content.index("Carl Consultant (carl@rijksoverheid.nl)") > heading
        assert reverse("admin-users") in content[heading:]

    def test_annotated_file_download(self):
        response = self.upload(
            _csv(
                {"Opdracht - naam": "Goed"},
                {"Opdracht - naam": "Fout", "Opdracht - startdatum": "nooit"},
            )
        )

        content = response.content.decode()
        assert "Import gedeeltelijk geslaagd" in content
        assert reverse("assignment-import-errors") in content

        download = self.client.get(reverse("assignment-import-errors"))
        assert download["Content-Type"] == XLSX
        assert download["Content-Disposition"] == 'attachment; filename="opdracht_import_meldingen.xlsx"'
        header, *rows = load_workbook(BytesIO(download.content)).active.iter_rows(values_only=True)
        assert header == (*ASSIGNMENT_IMPORT_COLUMNS, ERROR_COLUMN)
        rows = [dict(zip(header, row, strict=True)) for row in rows]
        assert [row["Opdracht - naam"] for row in rows] == ["Goed", "Fout"]
        assert rows[0][ERROR_COLUMN] in ("", None)
        assert "startdatum" in rows[1][ERROR_COLUMN]

    def test_downloaded_file_keeps_the_values_as_read(self):
        """A date cell comes back as the text Wies read, so the fixed file reads the same."""
        values = DEFAULT_ROW | {"Opdracht - startdatum": dt.date(2026, 1, 1), "Opdracht - einddatum": "nooit"}
        values |= {PROJECT_ID: "", PLACEMENT_ID: 10231}
        self.upload(_xlsx([list(ASSIGNMENT_IMPORT_COLUMNS), [values[c] for c in ASSIGNMENT_IMPORT_COLUMNS]]))

        download = self.client.get(reverse("assignment-import-errors"))

        header, row = load_workbook(BytesIO(download.content)).active.iter_rows(values_only=True)
        row = dict(zip(header, row, strict=True))
        assert row["Opdracht - startdatum"] == "01-01-2026"
        assert row[PLACEMENT_ID] == "10231"

    def test_reuploading_the_downloaded_file_keeps_one_error_column(self):
        self.upload(_csv({"Opdracht - startdatum": "nooit"}))
        first = self.client.get(reverse("assignment-import-errors"))
        assert first.status_code == 200

        self.upload(first.content)

        again = self.client.get(reverse("assignment-import-errors"))
        header = next(load_workbook(BytesIO(again.content)).active.iter_rows(values_only=True))
        assert header.count(ERROR_COLUMN) == 1

    def test_fixed_download_imports(self):
        """The intended round trip: download the errors, fix the row, upload the same file."""
        self.upload(_csv({"Opdracht - startdatum": "nooit"}))
        workbook = load_workbook(BytesIO(self.client.get(reverse("assignment-import-errors")).content))
        sheet = workbook.active
        sheet.cell(row=2, column=ASSIGNMENT_IMPORT_COLUMNS.index("Opdracht - startdatum") + 1, value="01-01-2026")
        out = BytesIO()
        workbook.save(out)

        content = self.upload(out.getvalue()).content.decode()

        assert "Import geslaagd" in content
        assert Assignment.objects.count() == 1

    def test_error_download_is_gone_after_a_clean_upload(self):
        self.upload(_csv({"Opdracht - startdatum": "nooit"}))
        self.upload(_csv({}))

        assert self.client.get(reverse("assignment-import-errors")).status_code == 404


class ImportPermissionTest(TestCase):
    """Importing makes users and replaces opdrachten: Business Manager and Gebruikersbeheerder both."""

    BUSINESS_MANAGER = ("add_assignment", "add_service", "add_placement", "add_colleague")

    def setUp(self):
        self.user = User.objects.create_user(email="importeur@rijksoverheid.nl")
        self.client.force_login(self.user)

    def assert_status(self, status):
        assert self.client.get(reverse("assignment-import")).status_code == status
        assert self.client.post(reverse("assignment-import")).status_code == status
        if status == 403:
            assert self.client.get(reverse("assignment-import-errors")).status_code == 403

    def test_requires_login(self):
        self.client.logout()

        response = self.client.get(reverse("assignment-import"))

        assert response.status_code == 302

    def test_no_permissions_is_refused(self):
        self.assert_status(403)

    def test_business_manager_alone_is_refused(self):
        _grant(self.user, *self.BUSINESS_MANAGER)

        self.assert_status(403)

    def test_user_admin_alone_is_refused(self):
        _grant(self.user, "add_user", "change_user", "view_user", "delete_user")

        self.assert_status(403)

    def test_both_roles_may_import(self):
        _grant(self.user, *self.BUSINESS_MANAGER, "add_user")

        self.assert_status(200)
