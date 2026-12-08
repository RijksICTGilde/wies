from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from wies.core.models import Assignment, Colleague, Event, Placement, Service, Skill, Suborganization
from wies.core.services.assignments import OTYS_SUBORGANIZATIONS
from wies.core.tests.role_helpers import STAFF_EMAIL, make_staff_user

User = get_user_model()


class RemoveSuborganizationPlacementsTest(TestCase):
    def setUp(self):
        self.gilde = Suborganization.objects.create(name="Rijks ICT Gilde")
        self.other = Suborganization.objects.create(name="Bedrijfsvoering")
        self.skill = Skill.objects.create(name="Developer")
        self.counter = 0

    def _colleague(self, suborganization, source="wies"):
        self.counter += 1
        return Colleague.objects.create(
            name=f"Collega {self.counter}",
            email=f"collega{self.counter}@rijksoverheid.nl",
            source=source,
            suborganization=suborganization,
        )

    def _assignment(self, name, source="wies"):
        return Assignment.objects.create(name=name, source=source)

    def _service(self, assignment, *colleagues, source="wies"):
        service = Service.objects.create(assignment=assignment, skill=self.skill, source=source)
        for colleague in colleagues:
            Placement.objects.create(colleague=colleague, service=service, source=source)
        return service

    def _run(self, *args):
        out = StringIO()
        call_command("remove_suborganization_placements", "--suborganization", "Rijks ICT Gilde", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_reports_without_deleting(self):
        assignment = self._assignment("Alleen gilde")
        self._service(assignment, self._colleague(self.gilde))

        output = self._run()

        assert "Alleen gilde (opdracht verwijderd)" in output
        assert "Zou verwijderen: 1 plaatsingen, 1 rollen en 1 opdrachten." in output
        assert Placement.objects.count() == 1
        assert Assignment.objects.filter(pk=assignment.pk).exists()
        assert not Event.objects.exists()

    def test_assignment_with_only_gilde_placements_is_deleted(self):
        assignment = self._assignment("Alleen gilde")
        colleague = self._colleague(self.gilde)
        self._service(assignment, colleague)

        self._run("--apply")

        assert not Assignment.objects.filter(pk=assignment.pk).exists()
        assert not Service.objects.exists()
        # The person stays; only their placement goes.
        assert Colleague.objects.filter(pk=colleague.pk).exists()
        event = Event.objects.get(object_type="Assignment", action="delete")
        assert event.source == "system"
        assert event.object_id == assignment.pk
        assert event.context["services"] == [f"Developer ({colleague.name})"]

    def test_other_colleagues_keep_their_placement_and_role(self):
        assignment = self._assignment("Gemengd")
        stays = self._colleague(self.other)
        shared = self._service(assignment, self._colleague(self.gilde), stays)
        emptied = self._service(assignment, self._colleague(self.gilde))

        self._run("--apply")

        assert list(Placement.objects.values_list("colleague", flat=True)) == [stays.pk]
        assert Service.objects.filter(pk=shared.pk).exists()
        assert not Service.objects.filter(pk=emptied.pk).exists()
        event = Event.objects.get(object_type="Assignment", action="update")
        assert event.source == "system"
        assert event.context["field_label"] == "Team"

    def test_open_aanvraag_keeps_the_assignment(self):
        assignment = self._assignment("Met aanvraag")
        self._service(assignment, self._colleague(self.gilde))
        aanvraag = self._service(assignment)

        self._run("--apply")

        assert Assignment.objects.filter(pk=assignment.pk).exists()
        assert list(assignment.services.all()) == [aanvraag]

    def test_otys_data_is_left_alone(self):
        assignment = self._assignment("Uit OTYS", source="otys_iir")
        colleague = self._colleague(self.gilde, source="otys_iir")
        self._service(assignment, colleague, source="otys_iir")

        output = self._run("--apply")

        assert Placement.objects.count() == 1
        assert Assignment.objects.filter(pk=assignment.pk).exists()
        assert "Verwijderd: 0 plaatsingen, 0 rollen en 0 opdrachten." in output

    def test_unknown_suborganization_fails_before_deleting(self):
        self._service(self._assignment("Alleen gilde"), self._colleague(self.gilde))

        with pytest.raises(CommandError, match="Onbekend onderdeel"):
            call_command("remove_suborganization_placements", "--suborganization", "Rijks ICT Gild", "--apply")

        assert Placement.objects.count() == 1


@override_settings(STAFF_EMAILS=[STAFF_EMAIL])
class OtysPlacementsStaffActionTest(TestCase):
    def setUp(self):
        for name in OTYS_SUBORGANIZATIONS:
            Suborganization.objects.create(name=name)
        gilde = Suborganization.objects.get(name="Rijks ICT Gilde")
        self.colleague = Colleague.objects.create(
            name="Gerrit Gilde", email="gerrit@rijksoverheid.nl", source="wies", suborganization=gilde
        )
        self.assignment = Assignment.objects.create(name="Alleen gilde", source="wies")
        service = Service.objects.create(assignment=self.assignment, source="wies")
        Placement.objects.create(colleague=self.colleague, service=service, source="wies")
        self.user = make_staff_user()
        self.client.force_login(self.user)

    def _post(self, action):
        return self.client.post(reverse("staff-database"), {"action": action})

    def test_preview_lists_what_goes_without_deleting(self):
        response = self._post("otys_placements_preview")

        assert response.status_code == 200
        content = response.content.decode()
        assert "Gerrit Gilde" in content
        assert "Deze opdracht wordt verwijderd" in content
        assert 'value="otys_placements_apply"' in content
        assert Placement.objects.exists()

    def test_preview_without_placements_says_so(self):
        Placement.objects.all().delete()

        response = self._post("otys_placements_preview")

        assert "Geen plaatsingen gevonden" in response.content.decode()

    def test_preview_names_a_missing_suborganization(self):
        Suborganization.objects.get(name="Rijksconsultants").delete()

        response = self._post("otys_placements_preview")

        assert "Onbekend onderdeel: &#39;Rijksconsultants&#39;" in response.content.decode()

    def test_apply_deletes_and_logs_on_the_user(self):
        response = self._post("otys_placements_apply")

        assert response.status_code == 302
        assert not Assignment.objects.filter(pk=self.assignment.pk).exists()
        event = Event.objects.get(object_type="Assignment", action="delete")
        assert event.source == "user"
        assert event.user == self.user

    def test_non_staff_cannot_apply(self):
        self.client.force_login(User.objects.create_user(email="lezer@rijksoverheid.nl"))

        self._post("otys_placements_apply")

        assert Placement.objects.exists()
