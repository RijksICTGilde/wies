"""Linking a hand-entered Wies opdracht to the same opdracht from the OTYS upload."""

import datetime as dt

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from wies.core.models import Assignment, Colleague, Event, Placement, Service, Skill
from wies.core.services.manual_links import find_link_proposals, link_manual_to_imported, link_plan
from wies.core.tests.role_helpers import STAFF_EMAIL, make_business_manager_user, make_staff_user
from wies.core.tests.test_assignment_import import ImportTestCase, _csv

User = get_user_model()

JAN_1 = dt.date(2026, 1, 1)
DEC_31 = dt.date(2026, 12, 31)


class _Setup(TestCase):
    def setUp(self):
        self.anna = Colleague.objects.create(name="Anna", email="anna@rijksoverheid.nl", source="wies")
        self.bram = Colleague.objects.create(name="Bram", email="bram@rijksoverheid.nl", source="wies")
        self.manual = Assignment.objects.create(
            name="JusticeLink", source="wies", start_date=JAN_1, end_date=DEC_31, extra_info="Uit Wies"
        )
        self.imported = Assignment.objects.create(
            name="Software Engineer", source="otys_iir", source_id="JL-1", start_date=JAN_1, end_date=DEC_31
        )

    def place(self, assignment, colleague, **service_fields):
        service = Service.objects.create(assignment=assignment, source=assignment.source, **service_fields)
        if colleague is not None:
            Placement.objects.create(service=service, colleague=colleague, source=assignment.source)
        return service


class FindLinkProposalsTest(_Setup):
    def test_a_shared_colleague_in_an_overlapping_period_is_a_proposal(self):
        self.place(self.manual, self.anna)
        self.place(self.imported, self.anna)

        [proposal] = find_link_proposals()

        assert (proposal.manual, proposal.imported) == (self.manual, self.imported)
        assert proposal.shared == [self.anna]

    def test_no_shared_colleague_is_no_proposal(self):
        self.place(self.manual, self.anna)
        self.place(self.imported, self.bram)

        assert find_link_proposals() == []

    def test_periods_that_do_not_overlap_are_no_proposal(self):
        Assignment.objects.filter(pk=self.imported.pk).update(start_date=dt.date(2027, 1, 1), end_date=None)
        self.place(self.manual, self.anna)
        self.place(self.imported, self.anna)

        assert find_link_proposals() == []

    def test_the_otys_opdracht_sharing_the_most_colleagues_wins(self):
        other = Assignment.objects.create(name="Ander", source="otys_iir", start_date=JAN_1)
        self.place(self.manual, self.anna)
        self.place(self.manual, self.bram)
        self.place(other, self.anna)
        self.place(self.imported, self.anna)
        self.place(self.imported, self.bram)

        [proposal] = find_link_proposals()

        assert proposal.imported == self.imported
        assert proposal.shared == [self.anna, self.bram]

    def test_two_wies_opdrachten_are_never_paired(self):
        Assignment.objects.filter(pk=self.imported.pk).update(source="wies")
        self.place(self.manual, self.anna)
        self.place(self.imported, self.anna)

        assert find_link_proposals() == []


class LinkTest(_Setup):
    def setUp(self):
        super().setUp()
        self.staff = make_staff_user()
        self.skill = Skill.objects.create(name="Developer")

    def test_what_only_wies_holds_moves_over_and_the_wies_opdracht_goes(self):
        self.place(self.manual, self.anna, description="Bouwt de API", hours_per_week=32)
        twin = self.place(self.imported, self.anna, source_id="P1")
        vacancy = self.place(self.manual, None, skill=self.skill)
        extra = self.place(self.manual, self.bram, specific_start_date=dt.date(2026, 3, 1), period_source="SERVICE")

        link_manual_to_imported(self.manual, self.imported, self.staff)

        assert not Assignment.objects.filter(pk=self.manual.pk).exists()
        self.imported.refresh_from_db()
        assert self.imported.extra_info == "Uit Wies"
        twin.refresh_from_db()
        assert (twin.description, twin.hours_per_week) == ("Bouwt de API", 32)
        assert set(self.imported.services.values_list("id", flat=True)) == {twin.id, vacancy.id, extra.id}
        assert Placement.objects.filter(colleague=self.anna).count() == 1, "Anna stands on the opdracht once"
        extra.refresh_from_db()
        assert (extra.start_date, extra.source) == (dt.date(2026, 3, 1), "wies")
        event = Event.objects.get(object_id=self.imported.id, action="update")
        assert event.context == {"linked_from": "JusticeLink"}

    def test_a_row_shared_with_someone_not_in_otys_moves_without_the_doubled_placement(self):
        row = self.place(self.manual, self.anna)
        Placement.objects.create(service=row, colleague=self.bram, source="wies")
        self.place(self.imported, self.anna)

        link_manual_to_imported(self.manual, self.imported, self.staff)

        row.refresh_from_db()
        assert row.assignment == self.imported
        assert list(row.placements.values_list("colleague", flat=True)) == [self.bram.id]
        assert Placement.objects.filter(colleague=self.anna).count() == 1

    def test_what_otys_fills_in_is_kept(self):
        Assignment.objects.filter(pk=self.imported.pk).update(extra_info="Uit OTYS")
        self.imported.refresh_from_db()
        self.place(self.manual, self.anna, description="Wies-taken")
        twin = self.place(self.imported, self.anna, description="OTYS-taken")

        link_manual_to_imported(self.manual, self.imported, self.staff)

        self.imported.refresh_from_db()
        twin.refresh_from_db()
        assert self.imported.extra_info == "Uit OTYS"
        assert twin.description == "OTYS-taken"

    def test_the_plan_says_what_happens_per_row(self):
        self.place(self.manual, self.anna, description="Bouwt de API")
        self.place(self.imported, self.anna)
        self.place(self.manual, self.bram)

        plan = link_plan(self.manual, self.imported)

        assert plan["takes_description"] is True
        assert [(row["consultant"], row["action"]) for row in plan["rows"]] == [
            ("Anna", "Staat al in OTYS; de taken gaan over"),
            ("Bram", "Verhuist naar de OTYS-opdracht"),
        ]


@override_settings(STAFF_EMAILS=[STAFF_EMAIL])
class LinkViewTest(_Setup):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(make_staff_user())
        self.place(self.manual, self.anna)
        self.place(self.imported, self.anna)

    def post(self, **data):
        return self.client.post(reverse("staff-database"), data, headers={"HX-Request": "true"})

    def test_the_preview_offers_each_pair_its_own_button(self):
        content = self.post(action="link_otys_preview").content.decode()

        assert "<h3>JusticeLink</h3>" in content
        assert f'name="manual" value="{self.manual.public_id}"' in content
        assert 'text="Koppel aan Software Engineer"' in content

    def test_linking_one_pair_answers_with_its_outcome(self):
        response = self.post(action="link_otys_apply", manual=self.manual.public_id, imported=self.imported.public_id)

        assert response.status_code == 200
        assert 'text="Gekoppeld"' in response.content.decode()
        assert not Assignment.objects.filter(pk=self.manual.pk).exists()

    def test_swapped_or_unknown_ids_change_nothing(self):
        for manual, imported in (
            (self.imported.public_id, self.manual.public_id),
            ("geen-uuid", self.imported.public_id),
        ):
            with self.subTest(manual=manual):
                response = self.post(action="link_otys_apply", manual=manual, imported=imported)
                assert response.status_code == 404
        assert Assignment.objects.count() == 2

    def test_a_business_manager_cannot_link(self):
        self.client.force_login(make_business_manager_user())

        self.post(action="link_otys_apply", manual=self.manual.public_id, imported=self.imported.public_id)

        assert Assignment.objects.filter(pk=self.manual.pk).exists()


class LinkThenUploadTest(ImportTestCase):
    def test_what_moved_over_outlives_the_next_upload(self):
        content = _csv({"Opdracht - omschrijving": ""})
        self.run_import(content)
        imported = Assignment.objects.get(source="otys_iir")
        carl = Colleague.objects.get(email="carl@rijksoverheid.nl")
        manual = Assignment.objects.create(name="Handmatig", source="wies", extra_info="Uit Wies")
        Placement.objects.create(
            service=Service.objects.create(assignment=manual, source="wies"), colleague=carl, source="wies"
        )
        dora = Colleague.objects.create(name="Dora", email="dora@rijksoverheid.nl", source="wies")
        moved = Service.objects.create(assignment=manual, source="wies")
        Placement.objects.create(service=moved, colleague=dora, source="wies")
        link_manual_to_imported(manual, imported, self.creator)

        result = self.run_import(content)

        assert result["success"] is True, result["errors"]
        imported.refresh_from_db()
        assert imported.extra_info == "Uit Wies"
        assert imported.services.filter(id=moved.id).exists()
