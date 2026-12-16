"""A Wies opdracht with team members from OTYS: the import adds them by the opdracht's
Wies-id and keeps them in line with the file, while the opdracht and its other members
stay Wies's to edit. The OTYS members are read-only in Wies."""

import csv
import datetime as dt
from io import StringIO
from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from wies.core.editables.assignment import AssignmentEditables
from wies.core.editables.service import ServiceEditables
from wies.core.models import Assignment, Colleague, Placement, Service, Skill
from wies.core.permission_engine import (
    WIES_SOURCED,
    Grant,
    Role,
    Rule,
    Verb,
    _Condition,
    has_permission,
    has_permission_regardless_of_source,
)
from wies.core.roles import ROLE_BUSINESS_MANAGER
from wies.core.services.placements import (
    ASSIGNMENT_IMPORT_COLUMNS,
    COL_WIES_ID,
    IMPORT_SOURCE,
    OPTIONAL_IMPORT_COLUMNS,
)
from wies.core.services.skills import skill_is_locked
from wies.core.tests.role_helpers import make_business_manager_user
from wies.core.tests.test_assignment_import import DEFAULT_ROW, NO_CONSULTANT, ImportTestCase
from wies.rijksauth.models import User

PLACEMENT_ID = "Plaatsing - id"
PROJECT_ID = "Project - id"


def _csv(*rows):
    """Rows as in ``test_assignment_import._csv``, with the optional Wies-id column."""
    out = StringIO()
    writer = csv.DictWriter(out, fieldnames=(*ASSIGNMENT_IMPORT_COLUMNS, *OPTIONAL_IMPORT_COLUMNS))
    writer.writeheader()
    for position, row in enumerate(rows, start=1):
        full = DEFAULT_ROW | {PLACEMENT_ID: f"P{position}", PROJECT_ID: "", COL_WIES_ID: ""} | row
        writer.writerow(full)
    return out.getvalue()


def _wies_row(assignment, **overrides):
    """A row naming ``assignment``; its opdracht columns are blank, as Wies keeps them."""
    blank = dict.fromkeys(
        (
            "Opdracht - naam",
            "Opdracht - omschrijving",
            "Business manager - voornaam",
            "Business manager - achternaam",
            "Business manager - email",
        ),
        "",
    )
    return blank | {COL_WIES_ID: str(assignment.public_id)} | overrides


class MixedImportTest(ImportTestCase):
    def setUp(self):
        super().setUp()
        self.owner = Colleague.objects.create(name="Wies BM", email="wiesbm@rijksoverheid.nl", source="wies")
        self.assignment = Assignment.objects.create(
            name="Samen",
            extra_info="Van Wies",
            owner=self.owner,
            start_date=dt.date(2026, 1, 1),
            end_date=dt.date(2026, 12, 31),
            source="wies",
        )
        self.wies_service = Service.objects.create(assignment=self.assignment, source="wies", description="eigen")

    def test_rows_with_a_wies_id_join_the_wies_opdracht(self):
        result = self.run_import(_csv(_wies_row(self.assignment)))

        assert result["success"], result["errors"]
        assert result["assignments_linked"] == 1
        assert result["assignments_created"] == 0
        assert Assignment.objects.get() == self.assignment
        otys = self.assignment.services.get(source=IMPORT_SOURCE)
        assert otys.source_id == "P1"
        assert otys.placements.get().colleague.email == "carl@rijksoverheid.nl"

    def test_the_wies_opdracht_keeps_its_details(self):
        self.run_import(
            _csv(_wies_row(self.assignment, **{"Opdracht - naam": "Anders", "Opdracht - omschrijving": "Uit OTYS"}))
        )

        self.assignment.refresh_from_db()
        assert self.assignment.name == "Samen"
        assert self.assignment.extra_info == "Van Wies"
        assert self.assignment.owner == self.owner
        assert (self.assignment.start_date, self.assignment.end_date) == (dt.date(2026, 1, 1), dt.date(2026, 12, 31))
        assert self.assignment.source == "wies"
        assert self.assignment.source_id == ""

    def test_a_row_without_dates_follows_the_wies_opdracht(self):
        self.run_import(_csv(_wies_row(self.assignment, **{"Opdracht - startdatum": "", "Opdracht - einddatum": ""})))

        otys = self.assignment.services.get(source=IMPORT_SOURCE)
        assert otys.period_source == Service.ASSIGNMENT

    def test_wies_members_and_opdracht_survive_reuploads(self):
        self.run_import(_csv(_wies_row(self.assignment), _wies_row(self.assignment)))
        result = self.run_import(_csv(_wies_row(self.assignment)))

        assert result["placements_deleted"] == 1
        assert list(self.assignment.services.filter(source=IMPORT_SOURCE).values_list("source_id", flat=True)) == ["P1"]
        assert Service.objects.filter(pk=self.wies_service.pk).exists()

        # A file without the opdracht removes its OTYS members, never the opdracht or its own.
        self.run_import(_csv({}))

        assert Assignment.objects.filter(pk=self.assignment.pk).exists()
        assert list(self.assignment.services.all()) == [self.wies_service]

    def test_one_wies_id_spelled_two_ways_is_one_opdracht(self):
        result = self.run_import(
            _csv(
                _wies_row(self.assignment, **{PROJECT_ID: "PRJ-1"}),
                _wies_row(self.assignment, **{PROJECT_ID: "PRJ-1", COL_WIES_ID: self.assignment.public_id.hex.upper()}),
            )
        )

        assert result["errors"] == []
        assert result["assignments_linked"] == 1
        assert self.assignment.services.filter(source=IMPORT_SOURCE).count() == 2

    def test_unknown_wies_id_is_an_error(self):
        result = self.run_import(_csv({"Opdracht - naam": "Goed"}, {COL_WIES_ID: "geen-uuid"}))

        assert any("Rij 3:" in error and "onbekende Wies-opdracht" in error for error in result["errors"])
        assert not self.assignment.services.filter(source=IMPORT_SOURCE).exists()

    def test_wies_id_of_an_otys_opdracht_is_an_error(self):
        self.run_import(_csv({PROJECT_ID: "PRJ-1"}))
        otys = Assignment.objects.get(source=IMPORT_SOURCE)

        result = self.run_import(_csv({PROJECT_ID: "PRJ-1"}, _wies_row(otys)))

        assert any("Rij 3:" in error and "opdracht uit OTYS" in error for error in result["errors"])

    def test_project_with_and_without_wies_id_is_an_error(self):
        result = self.run_import(_csv({PROJECT_ID: "PRJ-1"}, _wies_row(self.assignment, **{PROJECT_ID: "PRJ-1"})))

        assert result["imported"] is False
        assert any("Rij 2:" in error and COL_WIES_ID in error for error in result["errors"])
        assert any("Rij 3:" in error and COL_WIES_ID in error for error in result["errors"])

    def test_an_otys_opdracht_moves_onto_the_wies_opdracht(self):
        self.run_import(_csv({PROJECT_ID: "PRJ-1"}))
        service = Service.objects.get(source=IMPORT_SOURCE)

        result = self.run_import(_csv(_wies_row(self.assignment, **{PROJECT_ID: "PRJ-1"})))

        assert result["assignments_deleted"] == 1
        assert list(Assignment.objects.all()) == [self.assignment]
        service.refresh_from_db()
        assert service.assignment == self.assignment

    def test_a_row_that_lost_its_wies_id_never_takes_the_wies_opdracht(self):
        self.run_import(_csv(_wies_row(self.assignment)))

        result = self.run_import(_csv({"Opdracht - naam": "Los"}))

        assert result["assignments_created"] == 1
        self.assignment.refresh_from_db()
        assert self.assignment.name == "Samen"
        moved = Service.objects.get(source=IMPORT_SOURCE)
        assert moved.assignment.name == "Los"
        assert moved.assignment.source == IMPORT_SOURCE

    def test_a_faulty_row_keeps_the_previous_otys_members(self):
        self.run_import(_csv(_wies_row(self.assignment)))

        self.run_import(
            _csv(
                {"Opdracht - naam": "Goed", PLACEMENT_ID: "P9"},
                _wies_row(self.assignment, **{PLACEMENT_ID: "P1", "Consultant - Rol": ""}),
            )
        )

        assert self.assignment.services.filter(source=IMPORT_SOURCE, source_id="P1").exists()

    def test_an_open_request_from_otys(self):
        result = self.run_import(_csv(_wies_row(self.assignment, **NO_CONSULTANT)))

        assert result["open_services_created"] == 1
        assert not Placement.objects.filter(service__source=IMPORT_SOURCE).exists()


class _MixedTeamCase(TestCase):
    """A Wies opdracht with a Wies and an OTYS member; consultant Carl is placed on both."""

    HX = {"HX-Request": "true", "HX-Target": "side-panel-content"}

    def setUp(self):
        self.bm = make_business_manager_user()
        self.bm.onboarding_completed_at = timezone.now()
        self.bm.save()
        self.client = Client()
        self.client.force_login(self.bm)
        self.skill = Skill.objects.create(name="Developer")
        self.assignment = Assignment.objects.create(name="Samen", source="wies", owner=self.bm.colleague)
        self.wies_service = Service.objects.create(assignment=self.assignment, skill=self.skill, source="wies")
        self.otys_service = Service.objects.create(
            assignment=self.assignment, skill=self.skill, source=IMPORT_SOURCE, source_id="P1"
        )
        self.consultant_user = User.objects.create_user(
            email="carl@rijksoverheid.nl", onboarding_completed_at=timezone.now()
        )
        consultant = Colleague.objects.create(
            name="Carl", email="carl@rijksoverheid.nl", source="wies", user=self.consultant_user
        )
        self.otys_placement = Placement.objects.create(
            colleague=consultant, service=self.otys_service, source=IMPORT_SOURCE, source_id="P1"
        )
        self.wies_placement = Placement.objects.create(colleague=consultant, service=self.wies_service, source="wies")


class MixedPermissionTest(_MixedTeamCase):
    def test_business_manager_edits_the_opdracht_and_its_wies_members_only(self):
        assert has_permission(Verb.UPDATE, self.assignment, self.bm)
        assert has_permission(Verb.DELETE, self.assignment, self.bm)
        assert has_permission(Verb.UPDATE, self.wies_service, self.bm)
        assert has_permission(Verb.UPDATE, self.wies_placement, self.bm)
        assert not has_permission(Verb.UPDATE, self.otys_service, self.bm)
        assert not has_permission(Verb.UPDATE, self.otys_placement, self.bm)

    def test_placed_consultant_keeps_the_tasks_up_on_both_rows(self):
        """Taken are the consultant's own words, also on a row OTYS keeps."""
        description = ServiceEditables.description
        assert has_permission(Verb.UPDATE, self.wies_service, self.consultant_user, description)
        assert has_permission(Verb.UPDATE, self.otys_service, self.consultant_user, description)

    def test_otys_member_cannot_be_edited_or_deleted(self):
        edit = self.client.post(
            reverse("assignment-member-edit", args=[self.assignment.public_id]),
            {
                "service_public_id": str(self.otys_service.public_id),
                "skill": str(self.skill.public_id),
                "is_filled": "aanvraag",
                "has_custom_period": "on",
            },
        )
        delete = self.client.post(
            reverse("assignment-member-delete", args=[self.assignment.public_id, self.otys_service.public_id])
        )

        assert edit.status_code == 403
        assert delete.status_code == 403
        assert Service.objects.filter(pk=self.otys_service.pk).exists()

    def test_wies_member_can_still_be_deleted_and_added(self):
        delete = self.client.post(
            reverse("assignment-member-delete", args=[self.assignment.public_id, self.wies_service.public_id])
        )
        add = self.client.post(
            reverse("assignment-member-edit", args=[self.assignment.public_id]),
            {"skill": str(self.skill.public_id), "is_filled": "aanvraag", "has_custom_period": "on"},
        )

        assert delete.status_code == 204
        assert add.status_code == 204, add.content
        assert self.assignment.services.filter(source="wies").count() == 1

    def test_panel_marks_the_otys_members(self):
        body = self.client.get(reverse("home"), {"opdracht": self.assignment.public_id}, headers=self.HX)

        self.assertContains(body, "Deels beheerd in OTYS")
        self.assertContains(body, "</nldd-icon>Beheerd in OTYS", count=1)
        self.assertContains(
            body, reverse("assignment-member-delete", args=[self.assignment.public_id, self.wies_service.public_id])
        )
        self.assertNotContains(
            body, reverse("assignment-member-delete", args=[self.assignment.public_id, self.otys_service.public_id])
        )

    def test_otys_member_sheet_does_not_open(self):
        body = self.client.get(
            reverse("home"),
            {"opdracht": self.assignment.public_id, "bewerken": str(self.otys_service.public_id)},
            headers=self.HX,
        )

        self.assertNotContains(body, "data-member-form")

    def test_role_on_an_otys_member_is_locked(self):
        other = Skill.objects.create(name="Alleen Wies")
        Service.objects.create(assignment=self.assignment, skill=other, source="wies")

        assert skill_is_locked(self.skill)
        assert not skill_is_locked(other)

    def test_deleting_warns_about_the_otys_members(self):
        body = self.client.get(reverse("assignment-delete", args=[self.assignment.public_id]))

        self.assertContains(body, "teamleden uit OTYS verdwijnen ook")


class SourceNotesTest(_MixedTeamCase):
    """ "Beheerd in OTYS" explains a missing pencil, so it is said only to whoever would
    otherwise have had one, and on a consultant's own row."""

    def setUp(self):
        super().setUp()
        self.reader = User.objects.create_user(email="lezer@rijksoverheid.nl", onboarding_completed_at=timezone.now())
        Colleague.objects.create(name="Lezer", email="lezer@rijksoverheid.nl", source="wies", user=self.reader)
        self.otys_assignment = Assignment.objects.create(name="Uit OTYS", source=IMPORT_SOURCE)
        self.otys_request = Service.objects.create(
            assignment=self.otys_assignment, skill=self.skill, source=IMPORT_SOURCE
        )

    def _panel(self, user, **params):
        self.client.force_login(user)
        return self.client.get(reverse("home"), params, headers=self.HX).content.decode()

    def test_the_rule_regardless_of_source(self):
        services = AssignmentEditables.services
        assert has_permission_regardless_of_source(Verb.UPDATE, self.otys_assignment, self.bm, services)
        assert has_permission_regardless_of_source(Verb.UPDATE, self.otys_service, self.bm)
        assert not has_permission(Verb.UPDATE, self.otys_service, self.bm)
        assert not has_permission_regardless_of_source(Verb.UPDATE, self.otys_assignment, self.reader, services)

    def test_a_grant_that_requires_wies_is_set_aside_too(self):
        name = AssignmentEditables.name
        assert has_permission_regardless_of_source(Verb.UPDATE, self.otys_assignment, self.bm, name)
        assert not has_permission(Verb.UPDATE, self.otys_assignment, self.bm, name)

    def test_only_the_source_condition_is_set_aside(self):
        class _Never(_Condition):
            label = "nooit"

            def holds(self, obj) -> bool:
                return False

        services = AssignmentEditables.services
        key = (Verb.UPDATE, Assignment, services.name)
        rule = Rule(
            verb=Verb.UPDATE,
            model=Assignment,
            field_name=services.name,
            label="test",
            grants=(Grant(Role(ROLE_BUSINESS_MANAGER)),),
            requires=(WIES_SOURCED, _Never()),
        )
        with patch.dict("wies.core.permission_engine._RULES", {key: rule}):
            assert not has_permission_regardless_of_source(Verb.UPDATE, self.otys_assignment, self.bm, services)

    def test_business_manager_sees_the_notes(self):
        mixed = self._panel(self.bm, opdracht=self.assignment.public_id)
        otys = self._panel(self.bm, opdracht=self.otys_assignment.public_id)
        request = self._panel(self.bm, aanvraag=self.otys_request.public_id)

        assert "Deels beheerd in OTYS" in mixed
        assert "</nldd-icon>Beheerd in OTYS" in mixed
        assert "Wordt beheerd in OTYS" in otys
        assert "Wordt beheerd in OTYS. Wijzigen kan alleen daar." in request

    def test_someone_without_the_right_sees_no_notes(self):
        mixed = self._panel(self.reader, opdracht=self.assignment.public_id)
        otys = self._panel(self.reader, opdracht=self.otys_assignment.public_id)
        request = self._panel(self.reader, aanvraag=self.otys_request.public_id)

        for body in (mixed, otys, request):
            assert "beheerd in OTYS" not in body.lower()
        # The source itself is a detail of the opdracht, not an explanation.
        assert "Externe bron" in otys

    def test_a_consultant_sees_the_note_on_their_own_row_only(self):
        body = self._panel(self.consultant_user, opdracht=self.assignment.public_id)

        assert "Deels beheerd in OTYS" not in body
        assert body.count("</nldd-icon>Beheerd in OTYS") == 1
