"""Beheer > Opdrachtrollen: rename, merge and delete the roles on an opdracht."""

import uuid
from datetime import date

import pytest
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse

from wies.core.models import Assignment, Colleague, Event, Placement, Service, Skill
from wies.core.roles import ROLE_BUSINESS_MANAGER, ROLE_CONSULTANT, ROLE_USER_ADMIN, setup_roles
from wies.core.services.skills import merge_skill
from wies.core.tests.role_helpers import STAFF_EMAIL, make_staff_user
from wies.core.views.skills import SKILLS_PER_PAGE
from wies.rijksauth.models import User


@override_settings(STAFF_EMAILS=[STAFF_EMAIL])
class SkillAdminTest(TestCase):
    def setUp(self):
        self.staff = make_staff_user()
        self.client.force_login(self.staff)

        self.developer = Skill.objects.create(name="Developer")
        self.ontwikkelaar = Skill.objects.create(name="Ontwikkelaar")
        self.unused = Skill.objects.create(name="Ongebruikt")

        self.assignment = Assignment.objects.create(
            name="A", source="wies", start_date=date(2020, 1, 1), end_date=date(2030, 1, 1)
        )
        self.colleague = Colleague.objects.create(name="Kees", email="kees@rijksoverheid.nl", source="wies")
        # An ended placement: hidden from most viewers, still has to move along.
        self.ended = Service.objects.create(
            assignment=self.assignment,
            skill=self.developer,
            source="wies",
            status="GESLOTEN",
            period_source=Service.SERVICE,
            specific_start_date=date(2020, 1, 1),
            specific_end_date=date(2021, 1, 1),
        )
        Placement.objects.create(colleague=self.colleague, service=self.ended, source="wies")
        self.request = Service.objects.create(assignment=self.assignment, skill=self.developer, source="wies")
        self.colleague.skills.add(self.developer, self.ontwikkelaar)

    def _url(self, name, skill):
        return reverse(name, kwargs={"public_id": skill.public_id})

    # --- access -------------------------------------------------------------

    def test_list_shows_roles_with_usage(self):
        response = self.client.get(reverse("skill-admin"))
        assert response.status_code == 200
        content = response.content.decode()
        assert "Developer" in content
        assert "1 plaatsing · 1 aanvraag" in content
        assert "Niet in gebruik" in content
        assert f'href="{reverse("skill-admin")}"' in content
        assert f'data-list-search="{reverse("skill-admin")}"' in content
        # Both the sidebar and the utility menu, which carry the same items.
        assert f'icon="business-suitcase" href="{reverse("skill-admin")}"' in content

    def test_search_returns_only_the_matching_roles(self):
        response = self.client.get(reverse("skill-admin"), {"zoek": " ONTWIK "}, headers={"HX-Request": "true"})
        content = response.content.decode()
        assert "<html" not in content
        assert "Ontwikkelaar" in content
        assert "Developer" not in content
        assert "1 opdrachtrol gevonden" in content

    def test_search_without_match_says_so(self):
        response = self.client.get(reverse("skill-admin"), {"zoek": "zzz"}, headers={"HX-Request": "true"})
        content = response.content.decode()
        assert "Geen opdrachtrollen gevonden." in content
        assert "0 opdrachtrollen gevonden" in content

    def test_long_list_comes_a_page_at_a_time(self):
        Skill.objects.bulk_create(Skill(name=f"Rol {i:03}") for i in range(SKILLS_PER_PAGE))
        content = self.client.get(reverse("skill-admin")).content.decode()
        assert content.count("<nldd-list-item>") == SKILLS_PER_PAGE
        assert 'text="Meer tonen"' in content
        assert "?pagina=2" in content

        # The next page comes as rows only, appended to the list.
        response = self.client.get(reverse("skill-admin"), {"pagina": 2}, headers={"HX-Request": "true"})
        content = response.content.decode()
        assert "<nldd-list " not in content
        assert content.count("<nldd-list-item>") == 3
        assert "Meer tonen" not in content

    def test_next_page_keeps_the_search(self):
        Skill.objects.bulk_create(Skill(name=f"Rol {i:03}") for i in range(SKILLS_PER_PAGE + 1))
        response = self.client.get(reverse("skill-admin"), {"zoek": "rol"}, headers={"HX-Request": "true"})
        assert "?zoek=rol&amp;pagina=2" in response.content.decode()

    def test_only_the_applicatiebeheerder_gets_in(self):
        setup_roles()
        urls = [
            reverse("skill-admin"),
            reverse("skill-create"),
            self._url("skill-rename", self.developer),
            self._url("skill-merge", self.developer),
            self._url("skill-delete", self.developer),
        ]
        for role in (ROLE_CONSULTANT, ROLE_BUSINESS_MANAGER, ROLE_USER_ADMIN):
            user = User.objects.create_user(email=f"{role}@rijksoverheid.nl")
            user.groups.add(Group.objects.get(name=role))
            self.client.force_login(user)
            for url in urls:
                with self.subTest(role=role, url=url):
                    response = self.client.get(url)
                    assert response.status_code == 302
                    assert response["Location"].startswith("/geen-toegang/")
            post = self.client.post(self._url("skill-delete", self.unused))
            assert post.status_code == 302
        assert Skill.objects.filter(pk=self.unused.pk).exists()

    def test_sidebar_link_only_for_the_applicatiebeheerder(self):
        setup_roles()
        user = User.objects.create_user(email="ub@rijksoverheid.nl")
        user.groups.add(Group.objects.get(name=ROLE_USER_ADMIN))
        self.client.force_login(user)
        content = self.client.get(reverse("label-admin")).content.decode()
        assert reverse("skill-admin") not in content

    def test_unknown_role_is_404(self):
        response = self.client.get(reverse("skill-rename", kwargs={"public_id": uuid.uuid4()}))
        assert response.status_code == 404

    # --- create -------------------------------------------------------------

    def test_create(self):
        assert "nldd-sheet" in self.client.get(reverse("skill-create")).content.decode()
        response = self.client.post(reverse("skill-create"), {"name": "  Data scientist "})
        assert response["HX-Redirect"] == reverse("skill-admin")
        assert Skill.objects.filter(name="Data scientist").exists()

    def test_create_duplicate_in_other_case_is_refused(self):
        response = self.client.post(reverse("skill-create"), {"name": "developer"})
        assert "HX-Redirect" not in response
        content = response.content.decode()
        assert "Er bestaat al een rol met deze naam." in content
        assert "Samenvoegen" not in content
        assert Skill.objects.filter(name__iexact="developer").count() == 1

    def test_create_without_name_is_refused(self):
        count = Skill.objects.count()
        response = self.client.post(reverse("skill-create"), {"name": ""})
        assert "HX-Redirect" not in response
        assert Skill.objects.count() == count

    def test_name_field_shows_the_limit_and_does_not_cut_off(self):
        content = self.client.get(reverse("skill-create")).content.decode()
        assert "Maximaal 30 tekens" in content
        assert "maxlength" not in content

    def test_create_too_long_name_is_refused(self):
        count = Skill.objects.count()
        response = self.client.post(reverse("skill-create"), {"name": "Senior Product Owner Data en AI Platform"})
        assert "HX-Redirect" not in response
        assert "niet meer dan 30 tekens" in response.content.decode()
        assert Skill.objects.count() == count

    # --- rename -------------------------------------------------------------

    def test_rename(self):
        response = self.client.post(self._url("skill-rename", self.developer), {"name": "Software developer"})
        assert response["HX-Redirect"] == reverse("skill-admin")
        self.developer.refresh_from_db()
        assert self.developer.name == "Software developer"

    def test_rename_to_existing_name_in_other_case_is_refused(self):
        response = self.client.post(self._url("skill-rename", self.developer), {"name": "ontwikkelaar"})
        assert "HX-Redirect" not in response
        assert "Samenvoegen" in response.content.decode()
        self.developer.refresh_from_db()
        assert self.developer.name == "Developer"

    def test_rename_keeps_own_name_in_other_case(self):
        response = self.client.post(self._url("skill-rename", self.developer), {"name": "DEVELOPER"})
        assert response["HX-Redirect"] == reverse("skill-admin")

    # --- merge --------------------------------------------------------------

    def test_merge_moves_every_use_and_leaves_the_audit_trail(self):
        event = Event.objects.create(
            source="user",
            user_email="x@rijksoverheid.nl",
            object_type="Assignment",
            action="update",
            object_id=self.assignment.pk,
            context={"changes": [{"new": [{"skill_name": "Developer"}]}]},
        )
        response = self.client.get(self._url("skill-merge", self.developer))
        assert "nldd-sheet" in response.content.decode()
        assert ">Developer<" not in response.content.decode()  # not offered as its own target

        response = self.client.post(
            self._url("skill-merge", self.developer), {"target": str(self.ontwikkelaar.public_id)}
        )
        assert response["HX-Redirect"] == reverse("skill-admin")
        assert not Skill.objects.filter(pk=self.developer.pk).exists()
        self.ended.refresh_from_db()
        self.request.refresh_from_db()
        assert self.ended.skill == self.ontwikkelaar
        assert self.request.skill == self.ontwikkelaar
        assert list(self.colleague.skills.all()) == [self.ontwikkelaar]
        event.refresh_from_db()
        assert event.context["changes"][0]["new"][0]["skill_name"] == "Developer"

    def _team_events(self, assignment):
        return Event.objects.filter(object_type="Assignment", object_id=assignment.pk, context__field_name="services")

    def _skill_changes(self, event):
        return sorted((c["old"]["skill_name"], c["new"]["skill_name"]) for c in event.context["changes"])

    def test_merge_records_one_team_event_per_opdracht(self):
        other = Assignment.objects.create(name="B", source="wies")
        Service.objects.create(assignment=other, skill=self.developer, source="wies")
        self.client.post(self._url("skill-merge", self.developer), {"target": str(self.ontwikkelaar.public_id)})
        for assignment, uses in ((self.assignment, 2), (other, 1)):
            with self.subTest(assignment=assignment.name):
                (event,) = self._team_events(assignment)
                assert event.user == self.staff
                assert self._skill_changes(event) == [("Developer", "Ontwikkelaar")] * uses

    def test_rename_records_a_team_event(self):
        self.client.post(self._url("skill-rename", self.developer), {"name": "Software developer"})
        (event,) = self._team_events(self.assignment)
        assert self._skill_changes(event) == [("Developer", "Software developer")] * 2

    def test_delete_unused_records_no_event(self):
        self.client.post(self._url("skill-delete", self.unused))
        assert not Event.objects.filter(object_type="Assignment").exists()

    def test_other_methods_are_refused(self):
        for name in ("skill-rename", "skill-merge", "skill-delete"):
            with self.subTest(view=name):
                assert self.client.put(self._url(name, self.developer)).status_code == 405

    def test_merge_field_is_named_as_shown(self):
        content = self.client.get(self._url("skill-merge", self.developer)).content.decode()
        assert 'accessible-label="Samenvoegen met"' in content
        assert "Voeg rollen samen" in content
        assert "Vervangende rol" not in content

    def test_merge_without_target_is_refused(self):
        response = self.client.post(self._url("skill-merge", self.developer), {"target": ""})
        assert "HX-Redirect" not in response
        assert Skill.objects.filter(pk=self.developer.pk).exists()

    def test_merge_into_itself_is_refused(self):
        response = self.client.post(self._url("skill-merge", self.developer), {"target": str(self.developer.public_id)})
        assert "HX-Redirect" not in response
        assert Skill.objects.filter(pk=self.developer.pk).exists()

    def test_merge_service_refuses_itself(self):
        with pytest.raises(ValueError, match="itself"):
            merge_skill(self.developer, self.developer, request=None)

    # --- delete -------------------------------------------------------------

    def test_delete_unused_asks_confirmation_and_deletes(self):
        response = self.client.get(self._url("skill-delete", self.unused))
        content = response.content.decode()
        assert "nldd-modal-dialog" in content
        assert 'text="Verwijder rol"' in content
        assert "Behoud rol" in content
        response = self.client.post(self._url("skill-delete", self.unused))
        assert response["HX-Redirect"] == reverse("skill-admin")
        assert not Skill.objects.filter(pk=self.unused.pk).exists()

    def test_delete_in_use_asks_for_a_replacement(self):
        response = self.client.get(self._url("skill-delete", self.developer))
        content = response.content.decode()
        assert "nldd-sheet" in content
        assert "Vervangende rol" in content
        assert "De rol &#34;Developer&#34; wordt nog gebruikt: 1 plaatsing · 1 aanvraag." in content
        assert "Vervang en verwijder rol" in content

        response = self.client.post(self._url("skill-delete", self.developer))
        assert "HX-Redirect" not in response
        assert Skill.objects.filter(pk=self.developer.pk).exists()
        self.ended.refresh_from_db()
        assert self.ended.skill == self.developer

    def test_delete_in_use_with_replacement_moves_every_use(self):
        response = self.client.post(self._url("skill-delete", self.developer), {"target": str(self.unused.public_id)})
        assert response["HX-Redirect"] == reverse("skill-admin")
        assert not Skill.objects.filter(pk=self.developer.pk).exists()
        assert set(Service.objects.filter(skill=self.unused)) == {self.ended, self.request}


@override_settings(STAFF_EMAILS=[STAFF_EMAIL])
class SkillOnOtysAssignmentTest(TestCase):
    """A role on an opdracht from OTYS counts, but is OTYS's to change."""

    def setUp(self):
        self.client.force_login(make_staff_user())
        self.otys_role = Skill.objects.create(name="Uit OTYS")
        self.developer = Skill.objects.create(name="Developer")
        otys = Assignment.objects.create(name="O", source="otys_iir", source_id="1")
        wies = Assignment.objects.create(name="W", source="wies")
        self.otys_service = Service.objects.create(assignment=otys, skill=self.otys_role, source="otys_iir")
        self.wies_service = Service.objects.create(assignment=wies, skill=self.otys_role, source="wies")
        self.dev_service = Service.objects.create(assignment=wies, skill=self.developer, source="wies")

    def _url(self, name, skill):
        return reverse(name, kwargs={"public_id": skill.public_id})

    def test_counted_in_the_list_without_actions(self):
        content = self.client.get(reverse("skill-admin")).content.decode()
        assert "2 aanvragen · Beheerd in OTYS" in content
        assert self._url("skill-rename", self.otys_role) not in content
        assert self._url("skill-rename", self.developer) in content

    def test_every_change_is_refused_with_a_message(self):
        posts = {
            "skill-rename": {"name": "Anders"},
            "skill-merge": {"target": str(self.developer.public_id)},
            "skill-delete": {"target": str(self.developer.public_id)},
        }
        for name, data in posts.items():
            with self.subTest(view=name):
                content = self.client.get(self._url(name, self.otys_role)).content.decode()
                assert "nldd-modal-dialog" in content
                assert "opdrachten uit OTYS" in content

                response = self.client.post(self._url(name, self.otys_role), data)
                assert "HX-Redirect" not in response
                assert response["HX-Retarget"] == "#skillFormModal"
                assert "opdrachten uit OTYS" in response.content.decode()

        self.otys_role.refresh_from_db()
        assert self.otys_role.name == "Uit OTYS"
        assert set(Service.objects.filter(skill=self.otys_role)) == {self.otys_service, self.wies_service}

    def test_may_be_the_target_of_a_merge(self):
        response = self.client.post(self._url("skill-merge", self.developer), {"target": str(self.otys_role.public_id)})
        assert response["HX-Redirect"] == reverse("skill-admin")
        self.dev_service.refresh_from_db()
        assert self.dev_service.skill == self.otys_role

    def test_merge_service_refuses_it_as_source(self):
        with pytest.raises(ValueError, match="OTYS"):
            merge_skill(self.otys_role, self.developer, request=None)
