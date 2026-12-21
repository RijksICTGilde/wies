import datetime as dt
import importlib
import uuid

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from wies.core.editables.assignment import placement_audit_row
from wies.core.models import (
    Assignment,
    AssignmentOrganizationUnit,
    Colleague,
    Event,
    OrganizationUnit,
    Placement,
    Service,
    Skill,
)
from wies.core.tests.inline_edit_helpers import post_inline_edit
from wies.core.tests.role_helpers import grant_business_manager, grant_consultant
from wies.core.visibility_rules import PRIVACY_BM, PRIVACY_OWN

User = get_user_model()


class AssignmentEditAttributeTest(TestCase):
    """Tests for assignment inline editing."""

    def setUp(self):
        """Creates the users, colleagues and assignments used by the tests."""
        self.client = Client()

        self.user_with_permission = grant_business_manager(
            User.objects.create_user(
                email="perm@rijksoverheid.nl",
                first_name="User",
                last_name="WithPerm",
            )
        )

        # The owner holds the Business Manager role: ownership only grants edit rights
        # combined with Business Manager (see ``update_assignment`` in permissions.py).
        self.owner_user = grant_business_manager(
            User.objects.create_user(
                email="owner@rijksoverheid.nl",
                first_name="Owner",
                last_name="User",
            )
        )

        self.assigned_user = grant_consultant(
            User.objects.create_user(
                email="assigned@rijksoverheid.nl",
                first_name="Assigned",
                last_name="User",
            )
        )

        self.unrelated_user = User.objects.create_user(
            email="unrelated@rijksoverheid.nl",
            first_name="Unrelated",
            last_name="User",
        )

        self.owner_colleague = Colleague.objects.create(
            user=self.owner_user,
            name="Owner Colleague",
            email="owner@rijksoverheid.nl",
            source="wies",
        )

        self.assigned_colleague = Colleague.objects.create(
            user=self.assigned_user,
            name="Assigned Colleague",
            email="assigned@rijksoverheid.nl",
            source="wies",
        )

        # extra_info must exceed the fold threshold to exercise the toggle.
        self.assignment = Assignment.objects.create(
            name="Test Assignment",
            owner=self.owner_colleague,
            extra_info="Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 10,
            source="wies",
        )

        self.external_assignment = Assignment.objects.create(
            name="External Assignment",
            owner=self.owner_colleague,
            source="otys_iir",
        )

        self.service = Service.objects.create(
            description="Test Service",
            assignment=self.assignment,
            source="wies",
        )

        self.placement = Placement.objects.create(
            colleague=self.assigned_colleague,
            service=self.service,
        )

    # ========== Authentication & Authorization Tests ==========

    def test_assignment_edit_requires_login(self):
        """Anonymous users cannot edit assignments."""
        response = self.client.get(reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]))
        assert response.status_code in [302, 403]

    def test_assignment_edit_as_a_bdm(self):
        """A Business Manager can edit."""
        self.client.force_login(self.user_with_permission)

        response = post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Updated Assignment Name"},
        )

        assert response.status_code == 200
        self.assignment.refresh_from_db()
        assert self.assignment.name == "Updated Assignment Name"

    def test_assignment_edit_as_bdm_owner_without_permission(self):
        """The Business Manager owner can edit without an explicit Django permission."""
        self.client.force_login(self.owner_user)

        response = post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Owner Updated Name"},
        )

        assert response.status_code == 200
        self.assignment.refresh_from_db()
        assert self.assignment.name == "Owner Updated Name"

    def test_assigned_colleague_can_edit_name(self):
        """A consultant placed on the assignment can edit ``name``."""
        self.client.force_login(self.assigned_user)

        response = post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Colleague Updated Name"},
        )

        assert response.status_code == 200
        self.assignment.refresh_from_db()
        assert self.assignment.name == "Colleague Updated Name"

    def test_assigned_colleague_can_edit_extra_info(self):
        """Placed consultants do gain narrow access to ``extra_info`` (description)."""
        self.client.force_login(self.assigned_user)

        response = post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "extra_info"]),
            {"extra_info": "Description by colleague"},
        )

        assert response.status_code == 200
        self.assignment.refresh_from_db()
        assert self.assignment.extra_info == "Description by colleague"

    def test_assigned_colleague_cannot_edit_owner_field(self):
        """A placed consultant editing ``owner`` is denied and the DB is unchanged."""
        self.client.force_login(self.assigned_user)
        other_colleague = Colleague.objects.create(
            name="Other Business Manager",
            email="other-business_manager@rijksoverheid.nl",
            source="wies",
        )

        response = self.client.post(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "owner"]),
            {"owner": other_colleague.public_id},
        )

        assert response.status_code == 200
        self.assertContains(response, "geen rechten")
        self.assignment.refresh_from_db()
        assert self.assignment.owner_id == self.owner_colleague.id

    def test_assigned_colleague_cannot_edit_period(self):
        """Placed consultant cannot edit the looptijd group."""
        self.client.force_login(self.assigned_user)

        response = self.client.post(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "period"]),
            {"start_date": "2026-01-01", "end_date": "2026-12-31"},
        )

        assert response.status_code == 200
        self.assertContains(response, "geen rechten")
        self.assignment.refresh_from_db()
        assert self.assignment.start_date is None
        assert self.assignment.end_date is None

    def test_bdm_owner_can_edit_owner_field(self):
        """The Business Manager owner can edit the ``owner`` field, which the field permission
        must not block."""
        self.client.force_login(self.owner_user)
        new_business_manager_user = grant_business_manager(
            User.objects.create_user(
                email="new-business_manager@rijksoverheid.nl",
                first_name="New",
                last_name="Business Manager",
            )
        )
        new_bdm = Colleague.objects.create(
            user=new_business_manager_user,
            name="New Business Manager",
            email="new-business_manager@rijksoverheid.nl",
            source="wies",
        )

        response = post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "owner"]),
            {"owner": new_bdm.public_id},
        )

        assert response.status_code == 200
        self.assignment.refresh_from_db()
        assert self.assignment.owner_id == new_bdm.id

    def test_assignment_edit_as_unrelated_user_denied(self):
        """An unrelated user is denied, never with a bare 403, and nothing is saved."""
        self.client.force_login(self.unrelated_user)

        response = self.client.post(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Unauthorized Update"},
        )

        assert response.status_code == 200
        self.assertContains(response, "geen rechten")
        self.assignment.refresh_from_db()
        assert self.assignment.name == "Test Assignment"

    def test_external_source_assignment_not_editable_even_with_permission(self):
        """On an external-source (otys_iir) assignment the fields beyond name and
        description stay read-only, even with permission."""
        self.client.force_login(self.user_with_permission)

        owner_id = self.external_assignment.owner_id
        response = self.client.post(
            reverse("inline-edit", args=["assignment", self.external_assignment.public_id, "owner"]),
            {"owner": ""},
        )

        assert response.status_code == 200
        self.assertContains(response, "geen rechten")
        self.external_assignment.refresh_from_db()
        assert self.external_assignment.owner_id == owner_id

    def test_a_bdm_can_edit_assignment_owner(self):
        """A Business Manager can edit an assignment they don't own (#392)."""
        admin_user = grant_business_manager(
            User.objects.create_user(
                email="opdrachtbeheer@rijksoverheid.nl",
                first_name="Opdracht",
                last_name="Beheer",
            )
        )
        new_business_manager_user = grant_business_manager(
            User.objects.create_user(
                email="bdm2@rijksoverheid.nl",
                first_name="New",
                last_name="Business Manager",
            )
        )
        new_bdm = Colleague.objects.create(
            user=new_business_manager_user,
            name="New Business Manager",
            email="bdm2@rijksoverheid.nl",
            source="wies",
        )
        self.client.force_login(admin_user)

        response = post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "owner"]),
            {"owner": new_bdm.public_id},
        )

        assert response.status_code == 200
        self.assignment.refresh_from_db()
        assert self.assignment.owner_id == new_bdm.id

    @override_settings(STAFF_EMAILS=["staff@rijksoverheid.nl"])
    def test_bare_staff_member_cannot_edit_assignment(self):
        """The Applicatiebeheerder (STAFF_EMAILS) alone grants no edit rights."""
        staff_user = User.objects.create_user(email="staff@rijksoverheid.nl", first_name="Staff", last_name="Member")
        self.client.force_login(staff_user)

        response = self.client.post(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Attempted Update"},
        )

        assert response.status_code == 200
        self.assertContains(response, "geen rechten")
        self.assignment.refresh_from_db()
        assert self.assignment.name != "Attempted Update"

    def test_a_bdm_cannot_edit_external_source_assignment(self):
        """A Business Manager keeps a non-wies-sourced assignment's Business Manager
        to OTYS: the ``_is_wies_sourced`` gate runs before the role branch."""
        admin_user = grant_business_manager(
            User.objects.create_user(email="opdrachtbeheer@rijksoverheid.nl", first_name="O", last_name="B")
        )
        self.client.force_login(admin_user)

        owner_id = self.external_assignment.owner_id
        response = self.client.post(
            reverse("inline-edit", args=["assignment", self.external_assignment.public_id, "owner"]),
            {"owner": ""},
        )

        assert response.status_code == 200
        self.assertContains(response, "geen rechten")
        self.external_assignment.refresh_from_db()
        assert self.external_assignment.owner_id == owner_id

    # ========== Name Field Validation Tests ==========

    def test_assignment_name_edit_success(self):
        """A valid name is saved."""
        self.client.force_login(self.user_with_permission)

        response = post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Valid New Name"},
        )

        assert response.status_code == 200
        self.assignment.refresh_from_db()
        assert self.assignment.name == "Valid New Name"

    def test_assignment_name_validation(self):
        """An empty name returns a validation error."""
        self.client.force_login(self.user_with_permission)

        response = self.client.post(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]), {"name": ""}
        )

        assert response.status_code == 200
        self.assertContains(response, "Opdrachtnaam is verplicht")
        self.assignment.refresh_from_db()
        assert self.assignment.name == "Test Assignment"

    # ========== HTMX Workflow Tests ==========

    def test_assignment_edit_get_returns_edit_form(self):
        """GET with ``?edit=true`` returns the edit form; a plain GET returns
        the display partial."""
        self.client.force_login(self.user_with_permission)

        response = self.client.get(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]) + "?edit=true"
        )

        assert response.status_code == 200
        self.assertContains(response, "<form")
        self.assertContains(response, "Test Assignment")
        self.assertContains(response, 'name="name"')

    def test_assignment_edit_post_returns_display_view(self):
        """A valid POST returns the display view."""
        self.client.force_login(self.user_with_permission)

        response = post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Updated Name"},
        )

        assert response.status_code == 200
        self.assertContains(response, "Updated Name")
        self.assertNotContains(response, "<form")

    def test_assignment_edit_get_with_cancel_returns_display_view(self):
        """GET with ?cancel=true returns the display view without saving."""
        self.client.force_login(self.user_with_permission)

        response = self.client.get(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]) + "?cancel=true"
        )

        assert response.status_code == 200
        self.assertContains(response, "Test Assignment")
        # Should return display template, not form
        self.assertNotContains(response, "<input")

    def test_assignment_edit_validation_error_returns_form_with_errors(self):
        """An invalid POST returns the form with its error messages."""
        self.client.force_login(self.user_with_permission)

        response = self.client.post(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": ""},  # Empty (invalid)
        )

        assert response.status_code == 200
        self.assertContains(response, "<form")
        self.assertContains(response, "Opdrachtnaam is verplicht")

    # ========== Extra Info Client-Side Toggle Tests ==========

    def test_assignment_extra_info_long_text_has_toggle(self):
        """A long description renders as Markdown, collapsed, with a toggle."""
        self.client.force_login(self.user_with_permission)

        response = self.client.get(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "extra_info"]) + "?cancel=true"
        )

        assert response.status_code == 200
        self.assertContains(response, "Toon meer")
        # Collapsed by a class on our wrapper; ui_handlers.js lifts it, and
        # cv_clamp.js hides the toggle when the clamp cuts nothing.
        self.assertContains(response, 'class="wies-long-text wies-long-text--collapsed"')
        self.assertContains(response, "data-clamp-preview")
        self.assertContains(response, "data-reveal-when-clamped")
        self.assertContains(response, "Lorem ipsum dolor sit amet")

    def test_panel_shows_the_description_inside_the_data_tab(self):
        """The description renders inside the Gegevens tab.

        Above the tabs, a long text pushed the tabs and every field down while
        sitting outside the tab it belongs to (#576).
        """
        self.client.force_login(self.user_with_permission)
        response = self.client.get(
            f"/aanvragen/?opdracht={self.assignment.public_id}",
            headers={"hx-request": "true", "hx-target": "side-panel-content"},
        )
        body = response.content.decode()
        assert 'text="Omschrijving"' in body
        # "Toon meer" is bound by a delegated listener in ui_handlers.js; loading
        # that script only behind show_onboarding left the button dead here.
        page = self.client.get("/aanvragen/").content.decode()
        assert "js/ui_handlers.js" in page
        assert body.index("wies-long-text") > body.index('id="tab-panel-gegevens"')
        # Editing runs via "Gegevens wijzigen" at the top, not per row.
        assert "&veld=extra_info" not in body

    def test_assignment_extra_info_short_text_no_toggle(self):
        """A short description renders without a toggle."""
        self.client.force_login(self.user_with_permission)

        self.assignment.extra_info = "Short description"
        self.assignment.save()

        response = self.client.get(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "extra_info"]) + "?cancel=true"
        )

        assert response.status_code == 200

        self.assertNotContains(response, "Toon meer")

        # Not collapsed and no toggle: the short text stands in full.
        self.assertNotContains(response, "wies-long-text--collapsed")
        self.assertNotContains(response, "inline-edit-show-more")

        self.assertContains(response, "Short description")

    # ========== Edge Case Tests ==========

    def test_assignment_edit_invalid_attribute_returns_404(self):
        """An unknown attribute name returns 404."""
        self.client.force_login(self.user_with_permission)

        response = self.client.get(
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "invalid_field"])
        )

        assert response.status_code == 404

    def test_assignment_edit_nonexistent_object_indistinguishable_from_forbidden(self):
        """A nonexistent object PK returns the same denial partial as a forbidden
        one (HTTP 200 + denial banner), not a 404, so the endpoint can't be walked
        as a 404-vs-200 existence oracle over sequential PKs."""
        self.client.force_login(self.user_with_permission)

        response = self.client.get(reverse("inline-edit", args=["assignment", uuid.uuid4(), "name"]))

        assert response.status_code == 200
        self.assertContains(response, "geen rechten")

    # ========== Event Logging Tests ==========

    def test_assignment_edit_creates_event(self):
        """Editing an assignment creates an Assignment.update event."""
        self.client.force_login(self.user_with_permission)

        post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Event Test Name"},
        )

        event = Event.objects.get(object_type="Assignment", action="update")
        assert event.object_id == self.assignment.id
        assert event.user == self.user_with_permission
        assert event.user_email == "perm@rijksoverheid.nl"
        assert event.context["field_name"] == "name"
        assert event.context["field_label"] == "Opdrachtnaam"
        assert event.context["old_value"] == "Test Assignment"
        assert event.context["new_value"] == "Event Test Name"

    def test_assignment_edit_no_change_no_event(self):
        """Saving an unchanged value creates no event."""
        self.client.force_login(self.user_with_permission)

        post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Test Assignment"},  # Same as current value
        )

        assert not Event.objects.filter(object_type="Assignment", action="update").exists()

    def test_assignment_edit_event_stores_user(self):
        """The event stores the user FK for live lookups."""
        self.client.force_login(self.owner_user)

        post_inline_edit(
            self.client,
            reverse("inline-edit", args=["assignment", self.assignment.public_id, "name"]),
            {"name": "Owner Changed Name"},
        )

        event = Event.objects.get(object_type="Assignment", action="update")
        assert event.user == self.owner_user
        assert event.user_email == "owner@rijksoverheid.nl"

    # ========== Timeline Rendering Tests ==========

    def test_timeline_renders_textarea_change_with_toon_meer(self):
        """Long textarea changes render with the Toon meer pattern, not inline."""
        self.client.force_login(self.user_with_permission)
        long_old = "a" * 500
        long_new = "b" * 500
        Event.objects.create(
            user=self.user_with_permission,
            user_email=self.user_with_permission.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "extra_info",
                "field_label": "Opdrachtomschrijving",
                "old_value": long_old,
                "new_value": long_new,
            },
        )

        response = self.client.get(reverse("assignment-events-partial", args=[self.assignment.public_id]))

        assert response.status_code == 200
        self.assertContains(response, "heeft de opdrachtomschrijving gewijzigd.")
        self.assertContains(response, "wies-long-text--collapsed")
        self.assertContains(response, "inline-edit-show-more")
        self.assertContains(response, "Toon meer")
        self.assertNotContains(response, f'van "{long_old}"')

    def test_timeline_textarea_short_value_no_toggle(self):
        """Short textarea values render without the Toon meer toggle."""
        self.client.force_login(self.user_with_permission)
        Event.objects.create(
            user=self.user_with_permission,
            user_email=self.user_with_permission.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "extra_info",
                "field_label": "Opdrachtomschrijving",
                "old_value": "short old",
                "new_value": "short new",
            },
        )

        response = self.client.get(reverse("assignment-events-partial", args=[self.assignment.public_id]))

        assert response.status_code == 200
        self.assertContains(response, "short old")
        self.assertContains(response, "short new")
        self.assertNotContains(response, "inline-edit-show-more")

    def test_timeline_renders_collection_event_as_bullets(self):
        """A services-collection event renders its per-change deltas as bullets."""
        self.client.force_login(self.user_with_permission)
        Event.objects.create(
            user=self.user_with_permission,
            user_email=self.user_with_permission.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "services",
                "field_label": "Team",
                "changes": [
                    {
                        "old": None,
                        "new": {"id": 2, "skill_name": "Java", "colleague_name": None, "description": ""},
                    },
                ],
            },
        )

        response = self.client.get(reverse("assignment-events-partial", args=[self.assignment.public_id]))

        assert response.status_code == 200
        self.assertContains(response, "heeft Java (open) toegevoegd.")

    def test_timeline_renders_text_change_inline(self):
        """Text field changes render inline as "van X naar Y"."""
        self.client.force_login(self.user_with_permission)
        Event.objects.create(
            user=self.user_with_permission,
            user_email=self.user_with_permission.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "name",
                "field_label": "Opdrachtnaam",
                "old_value": "Old Name",
                "new_value": "New Name",
            },
        )

        response = self.client.get(reverse("assignment-events-partial", args=[self.assignment.public_id]))

        assert response.status_code == 200
        self.assertContains(response, "van &#34;Old Name&#34;")
        self.assertContains(response, "naar &#34;New Name&#34;")
        self.assertNotContains(response, "inline-edit-show-more")

    def test_timeline_legacy_event_without_field_type_renders_inline(self):
        """Events without field_type fall back to inline rendering."""
        self.client.force_login(self.user_with_permission)
        Event.objects.create(
            user=self.user_with_permission,
            user_email=self.user_with_permission.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "name",
                "field_label": "Opdrachtnaam",
                "old_value": "Legacy Old",
                "new_value": "Legacy New",
            },
        )

        response = self.client.get(reverse("assignment-events-partial", args=[self.assignment.public_id]))

        assert response.status_code == 200
        self.assertContains(response, "van &#34;Legacy Old&#34;")
        self.assertContains(response, "naar &#34;Legacy New&#34;")

    def test_timeline_renders_legacy_organizations_string_event(self):
        """Legacy ``organizations`` events stored their values as a Python repr
        string, which the current renderer crashes on with a ``TypeError``.

        The guard in ``_attach_audit_render_data`` catches it, logs the event id
        and field, and falls back to the raw context so the timeline renders.
        """
        self.client.force_login(self.user_with_permission)
        # Exact shape produced by the pre-#369 code path: str(old_value or "").
        legacy_old = "[{'organization': <OrganizationUnit: Ministerie van Financien>, 'role': 'PRIMARY'}]"
        legacy_new = (
            "[{'organization': <OrganizationUnit: Ministerie van Financien>, 'role': 'PRIMARY'}, "
            "{'organization': <OrganizationUnit: Ministerie van Buitenlandse Zaken>, 'role': 'INVOLVED'}]"
        )
        event = Event.objects.create(
            user=self.user_with_permission,
            user_email=self.user_with_permission.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "organizations",
                "field_label": "Opdrachtgever(s)",
                "old_value": legacy_old,
                "new_value": legacy_new,
            },
        )

        with self.assertLogs("wies.core.views", level="WARNING") as log_ctx:
            response = self.client.get(reverse("assignment-events-partial", args=[self.assignment.public_id]))

        assert response.status_code == 200
        self.assertContains(response, "heeft de opdrachtgevers")
        assert any(f"id={event.id}" in m and "field=organizations" in m for m in log_ctx.output), log_ctx.output

    def test_migration_scrubs_legacy_organizations_event_in_place(self):
        """The 0008 data migration blanks legacy string-valued ``organizations``
        events and leaves valid and unrelated events alone."""

        scrub_module = importlib.import_module("wies.core.migrations.0008_scrub_legacy_organizations_events")

        legacy = Event.objects.create(
            user=self.user_with_permission,
            user_email=self.user_with_permission.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "organizations",
                "field_label": "Opdrachtgever(s)",
                "old_value": "[{'organization': <OrganizationUnit: X>, 'role': 'PRIMARY'}]",
                "new_value": "[{'organization': <OrganizationUnit: Y>, 'role': 'PRIMARY'}]",
            },
        )
        valid = Event.objects.create(
            user=self.user_with_permission,
            user_email=self.user_with_permission.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "organizations",
                "field_label": "Opdrachtgever(s)",
                "old_value": [{"name": "X", "role": "PRIMARY"}],
                "new_value": [{"name": "Y", "role": "PRIMARY"}],
            },
        )
        unrelated = Event.objects.create(
            user=self.user_with_permission,
            user_email=self.user_with_permission.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "name",
                "field_label": "Opdrachtnaam",
                "old_value": "Oud",
                "new_value": "Nieuw",
            },
        )

        scrub_module.scrub_legacy_organizations_events(apps, schema_editor=None)

        legacy.refresh_from_db()
        valid.refresh_from_db()
        unrelated.refresh_from_db()

        assert legacy.context["old_value"] == []
        assert legacy.context["new_value"] == []
        assert valid.context["old_value"] == [{"name": "X", "role": "PRIMARY"}]
        assert valid.context["new_value"] == [{"name": "Y", "role": "PRIMARY"}]
        assert unrelated.context["old_value"] == "Oud"
        assert unrelated.context["new_value"] == "Nieuw"

    def test_events_partial_accessible_to_unrelated_user(self):
        """Any authenticated user can open the updates tab, not just Business Manager/placed colleagues."""
        self.client.force_login(self.unrelated_user)

        response = self.client.get(reverse("assignment-events-partial", args=[self.assignment.public_id]))

        assert response.status_code == 200

    def test_updates_tab_shown_for_otys_iir_assignment(self):
        """Consultants edit an opdracht from OTYS in Wies too, so it shows its updates."""
        self.client.force_login(self.owner_user)

        response = self.client.get(
            reverse("home") + f"?opdracht={self.external_assignment.public_id}",
            headers={"HX-Request": "true", "HX-Target": "side-panel-content"},
        )

        assert response.status_code == 200
        self.assertContains(response, 'id="tab-panel-updates"')

    def test_updates_tab_shown_for_wies_assignment(self):
        """For assignments with source='wies' the updates tab is rendered."""
        self.client.force_login(self.owner_user)

        response = self.client.get(
            reverse("home") + f"?opdracht={self.assignment.public_id}",
            headers={"HX-Request": "true", "HX-Target": "side-panel-content"},
        )

        assert response.status_code == 200
        self.assertContains(response, 'data-tab-panel="tab-panel-updates"')
        self.assertContains(response, 'id="tab-panel-updates"')


class TimelinePlacementPrivacyTests(TestCase):
    """The updates tab honours the team tab's placement-visibility rule.

    A planned or ended placement is private to the placed colleague and the
    Business Managers (the Business Manager role), so its colleague name must not surface in a
    Team event for anyone else.
    """

    def setUp(self):
        self.client = Client()
        self.owner_user = User.objects.create_user(email="owner@rijksoverheid.nl", first_name="O", last_name="wner")
        self.hidden_user = User.objects.create_user(email="hidden@rijksoverheid.nl", first_name="H", last_name="idden")
        self.unrelated_user = User.objects.create_user(email="other@rijksoverheid.nl", first_name="U", last_name="n")

        self.owner_colleague = Colleague.objects.create(
            user=self.owner_user, name="Owner Colleague", email="owner@rijksoverheid.nl", source="wies"
        )
        self.hidden_colleague = Colleague.objects.create(
            user=self.hidden_user, name="Hidden Colleague", email="hidden@rijksoverheid.nl", source="wies"
        )

        self.assignment = Assignment.objects.create(name="DTC4NL", owner=self.owner_colleague, source="wies")
        skill = Skill.objects.create(name="Software Engineer")
        self.service = Service.objects.create(description="", assignment=self.assignment, skill=skill, source="wies")

        # Not started yet, so private to the placed colleague and the BM.
        self.start = timezone.now().date() + dt.timedelta(days=30)
        self.placement = Placement.objects.create(
            colleague=self.hidden_colleague,
            service=self.service,
            specific_start_date=self.start,
            specific_end_date=self.start + dt.timedelta(days=90),
            period_source=Placement.PLACEMENT,
            source="wies",
        )
        self.event = self._team_event(
            [{"old": None, "new": self._row(self.service.id, "Software Engineer", self.hidden_colleague)}]
        )

    def _row(self, service_id, skill_name, colleague):
        return {
            "id": service_id,
            "skill_name": skill_name,
            "colleague_name": colleague.name if colleague else None,
            "colleague_id": colleague.id if colleague else None,
            "description": "",
            "has_custom_period": False,
            "start_date": self.start.isoformat(),
            "end_date": (self.start + dt.timedelta(days=90)).isoformat(),
        }

    def _team_event(self, changes):
        return Event.objects.create(
            user=self.owner_user,
            user_email=self.owner_user.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={"field_name": "services", "field_label": "Team", "changes": changes},
        )

    def _get_timeline(self, user):
        self.client.force_login(user)
        return self.client.get(reverse("assignment-events-partial", args=[self.assignment.public_id]))

    def test_hidden_colleague_name_not_leaked_to_unrelated_viewer(self):
        response = self._get_timeline(self.unrelated_user)

        assert response.status_code == 200
        self.assertNotContains(response, "Hidden Colleague")

    def test_event_dropped_entirely_when_all_changes_hidden(self):
        """The event is dropped whole, so an empty "wijzigde Team" cannot betray
        that a hidden placement exists."""
        response = self._get_timeline(self.unrelated_user)

        self.assertNotContains(response, "Team")
        self.assertContains(response, "Geen updates")

    def test_bdm_sees_the_full_history(self):
        business_manager_user = User.objects.create_user(
            email="business_manager@rijksoverheid.nl", first_name="B", last_name="dm"
        )
        Colleague.objects.create(
            user=business_manager_user, name="Bm Colleague", email="business_manager@rijksoverheid.nl", source="wies"
        )
        grant_business_manager(business_manager_user)

        response = self._get_timeline(business_manager_user)

        self.assertContains(response, "Software Engineer (Hidden Colleague) toegevoegd")

    def test_non_bdm_owner_no_longer_sees_hidden_history(self):
        # Ownership alone no longer grants visibility: an owner without the role is treated
        # like any unrelated viewer and the hidden name is filtered out.
        response = self._get_timeline(self.owner_user)

        self.assertNotContains(response, "Hidden Colleague")

    def test_placed_colleague_sees_their_own_placement(self):
        response = self._get_timeline(self.hidden_user)

        self.assertContains(response, "Software Engineer (Hidden Colleague) toegevoegd")

    def test_active_placement_name_stays_visible_to_everyone(self):
        """The rule hides planned/ended placements only; an active one is public."""
        Placement.objects.filter(pk=self.placement.pk).update(
            specific_start_date=timezone.now().date() - dt.timedelta(days=10),
            specific_end_date=timezone.now().date() + dt.timedelta(days=10),
        )

        response = self._get_timeline(self.unrelated_user)

        self.assertContains(response, "Software Engineer (Hidden Colleague) toegevoegd")

    def test_vacancy_change_stays_visible(self):
        """A vacancy names nobody, so it has nothing to hide."""
        self.event.delete()
        vacancy_service = Service.objects.create(
            description="", assignment=self.assignment, skill=Skill.objects.create(name="Communicatie"), source="wies"
        )
        self._team_event([{"old": None, "new": self._row(vacancy_service.id, "Communicatie Medewerker", None)}])

        response = self._get_timeline(self.unrelated_user)

        self.assertContains(response, "Communicatie Medewerker (open) toegevoegd")

    def _legacy_event(self):
        """Replaces the event with one from before the snapshot froze the colleague id."""
        self.event.delete()
        row = self._row(self.service.id, "Software Engineer", self.hidden_colleague)
        del row["colleague_id"]
        self._team_event([{"old": None, "new": row}])

    def test_legacy_row_without_colleague_id_is_not_matched_on_name(self):
        """No fallback on the name: not even the colleague it names gets the row (#551)."""
        self._legacy_event()

        response = self._get_timeline(self.hidden_user)

        self.assertNotContains(response, "Hidden Colleague")

    def test_legacy_row_without_colleague_id_stays_visible_to_bdm(self):
        self._legacy_event()
        business_manager_user = User.objects.create_user(email="bdm@rijksoverheid.nl", first_name="B", last_name="dm")
        Colleague.objects.create(
            user=business_manager_user, name="Business Manager Colleague", email="bdm@rijksoverheid.nl", source="wies"
        )
        grant_business_manager(business_manager_user)

        response = self._get_timeline(business_manager_user)

        self.assertContains(response, "Software Engineer (Hidden Colleague) toegevoegd")
        self.assertContains(response, PRIVACY_BM)

    def test_filter_does_not_query_per_event(self):
        """The visible-colleague set is resolved once per request, not per event.

        Asserted as "does not grow with the event count" rather than a fixed
        number, which would break on any unrelated query change.
        """
        self.client.force_login(self.unrelated_user)
        url = reverse("assignment-events-partial", args=[self.assignment.public_id])

        with CaptureQueriesContext(connection) as one_event:
            self.client.get(url)
        for _ in range(9):
            self._team_event(
                [{"old": None, "new": self._row(self.service.id, "Software Engineer", self.hidden_colleague)}]
            )
        with CaptureQueriesContext(connection) as ten_events:
            self.client.get(url)

        assert len(ten_events.captured_queries) == len(one_event.captured_queries)

    def test_non_team_events_are_unaffected(self):
        """Opdracht-level fields are on the Gegevens tab anyway."""
        self.event.delete()
        Event.objects.create(
            user=self.owner_user,
            user_email=self.owner_user.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "name",
                "field_label": "Opdrachtnaam",
                "old_value": "UX / UI advies",
                "new_value": "DTC4NL",
            },
        )

        response = self._get_timeline(self.unrelated_user)

        self.assertContains(response, "van &#34;UX / UI advies&#34;")


class TimelineColleagueIdentityTests(TestCase):
    """A team event belongs to a colleague, not to whoever carries that name (#551).

    The event row comes from the real snapshot builder rather than a hand-written
    dict, so these tests follow whatever the snapshot freezes.
    """

    def setUp(self):
        self.client = Client()
        self.owner_user = User.objects.create_user(email="owner@rijksoverheid.nl", first_name="O", last_name="wner")
        self.hidden_user = User.objects.create_user(email="hidden@rijksoverheid.nl", first_name="H", last_name="idden")
        self.unrelated_user = User.objects.create_user(email="other@rijksoverheid.nl", first_name="U", last_name="n")

        owner_colleague = Colleague.objects.create(
            user=self.owner_user, name="Owner Colleague", email="owner@rijksoverheid.nl", source="wies"
        )
        self.hidden_colleague = Colleague.objects.create(
            user=self.hidden_user, name="Hidden Colleague", email="hidden@rijksoverheid.nl", source="wies"
        )

        self.assignment = Assignment.objects.create(name="DTC4NL", owner=owner_colleague, source="wies")
        skill = Skill.objects.create(name="Software Engineer")
        service = Service.objects.create(description="", assignment=self.assignment, skill=skill, source="wies")

        # Not started yet, so private to the placed colleague and the BM.
        start = timezone.now().date() + dt.timedelta(days=30)
        self.placement = Placement.objects.create(
            colleague=self.hidden_colleague,
            service=service,
            specific_start_date=start,
            specific_end_date=start + dt.timedelta(days=90),
            period_source=Placement.PLACEMENT,
            source="wies",
        )
        Event.objects.create(
            user=self.owner_user,
            user_email=self.owner_user.email,
            object_type="Assignment",
            action="update",
            source="user",
            object_id=self.assignment.id,
            context={
                "field_name": "services",
                "field_label": "Team",
                "changes": [{"old": None, "new": placement_audit_row(self.placement)}],
            },
        )

    def _get_timeline(self, user):
        self.client.force_login(user)
        return self.client.get(reverse("assignment-events-partial", args=[self.assignment.public_id]))

    def _rename_placed_colleague(self):
        Colleague.objects.filter(pk=self.hidden_colleague.pk).update(name="Hidden Getrouwd")

    def _make_placement_active(self):
        today = timezone.now().date()
        Placement.objects.filter(pk=self.placement.pk).update(
            specific_start_date=today - dt.timedelta(days=10),
            specific_end_date=today + dt.timedelta(days=10),
        )

    def _namesake(self, email):
        user = User.objects.create_user(email=email, first_name="N", last_name="amesake")
        Colleague.objects.create(user=user, name="Hidden Colleague", email=email, source="wies")
        return user

    def test_placed_colleague_keeps_own_history_after_rename(self):
        self._rename_placed_colleague()

        response = self._get_timeline(self.hidden_user)

        self.assertContains(response, "Software Engineer (Hidden Colleague) toegevoegd")

    def test_public_placement_history_survives_rename(self):
        self._make_placement_active()
        self._rename_placed_colleague()

        response = self._get_timeline(self.unrelated_user)

        self.assertContains(response, "Software Engineer (Hidden Colleague) toegevoegd")

    def test_namesake_does_not_see_hidden_history(self):
        namesake = self._namesake("namesake@rijksoverheid.nl")

        response = self._get_timeline(namesake)

        self.assertNotContains(response, "Hidden Colleague")
        self.assertContains(response, "Geen updates")

    def test_bdm_namesake_gets_bdm_notice_not_own(self):
        """A BDM sees the row by role; sharing the name does not make it their own."""
        namesake = self._namesake("bdm-namesake@rijksoverheid.nl")
        grant_business_manager(namesake)

        response = self._get_timeline(namesake)

        self.assertContains(response, PRIVACY_BM)
        self.assertNotContains(response, PRIVACY_OWN)

    def test_placed_colleague_keeps_own_notice_after_rename(self):
        self._rename_placed_colleague()

        response = self._get_timeline(self.hidden_user)

        self.assertContains(response, PRIVACY_OWN)

    def test_public_placement_gets_no_notice_after_rename(self):
        """A row everyone sees carries no notice, whatever the colleague is called now."""
        self._make_placement_active()
        self._rename_placed_colleague()
        business_manager_user = User.objects.create_user(email="bdm@rijksoverheid.nl", first_name="B", last_name="dm")
        Colleague.objects.create(
            user=business_manager_user, name="Business Manager Colleague", email="bdm@rijksoverheid.nl", source="wies"
        )
        grant_business_manager(business_manager_user)

        response = self._get_timeline(business_manager_user)

        self.assertContains(response, "Software Engineer (Hidden Colleague) toegevoegd")
        self.assertNotContains(response, PRIVACY_BM)
        self.assertNotContains(response, PRIVACY_OWN)


class AssignmentDeleteViewTests(TestCase):
    """Only the Business Manager owner can delete a wies-sourced opdracht (#313);
    ownership without the Business Manager role grants nothing."""

    def setUp(self):
        self.client = Client()

        self.owner_user = grant_business_manager(
            User.objects.create_user(email="owner-del@rijksoverheid.nl", first_name="Owner", last_name="BM")
        )
        self.owner_colleague = Colleague.objects.create(
            user=self.owner_user, name="Owner BM", email="owner-del@rijksoverheid.nl", source="wies"
        )

        # A direct change_assignment grant is no role: it opens no delete.
        self.admin_user = User.objects.create_user(
            email="admin-del@rijksoverheid.nl", first_name="Admin", last_name="User"
        )
        self.admin_user.user_permissions.add(Permission.objects.get(codename="change_assignment"))

        self.placed_user = User.objects.create_user(
            email="placed-del@rijksoverheid.nl", first_name="Placed", last_name="User"
        )
        self.placed_colleague = Colleague.objects.create(
            user=self.placed_user, name="Placed User", email="placed-del@rijksoverheid.nl", source="wies"
        )

        self.unrelated_user = User.objects.create_user(
            email="unrelated-del@rijksoverheid.nl", first_name="U", last_name="User"
        )

        self.assignment = Assignment.objects.create(name="Te verwijderen", owner=self.owner_colleague, source="wies")
        self.service = Service.objects.create(description="Dienst X", assignment=self.assignment, source="wies")
        self.placement = Placement.objects.create(colleague=self.placed_colleague, service=self.service)

        self.external_assignment = Assignment.objects.create(
            name="Otys opdracht", owner=self.owner_colleague, source="otys_iir"
        )

        self.url = reverse("assignment-delete", args=[self.assignment.public_id])
        self.external_url = reverse("assignment-delete", args=[self.external_assignment.public_id])

    def test_bdm_owner_can_delete_wies_assignment(self):
        self.client.force_login(self.owner_user)
        assignment_id = self.assignment.id
        service_id = self.service.id
        placement_id = self.placement.id

        response = self.client.post(self.url)

        assert response.status_code == 200
        assert not Assignment.objects.filter(id=assignment_id).exists()
        assert not Service.objects.filter(id=service_id).exists()
        assert not Placement.objects.filter(id=placement_id).exists()

    def test_delete_records_audit_event_snapshot_format(self):
        """The audit Event captures the cascaded rows: the opdracht name, one
        "rol (occupant or open)" entry per service, and the org label per relation."""
        self.client.force_login(self.owner_user)
        self.service.skill = Skill.objects.create(name="Java")
        self.service.save()
        Service.objects.create(
            description="Open", assignment=self.assignment, skill=Skill.objects.create(name="Python"), source="wies"
        )
        org = OrganizationUnit.objects.create(name="minbzk", label="Ministerie van BZK")
        AssignmentOrganizationUnit.objects.create(assignment=self.assignment, organization=org)
        assignment_id = self.assignment.id

        self.client.post(self.url)

        event = Event.objects.get(object_type="Assignment", action="delete", object_id=assignment_id)
        assert event.user == self.owner_user
        assert event.context["name"] == "Te verwijderen"
        assert event.context["services"] == [f"Java ({self.placed_colleague.name})", "Python (open)"]
        assert event.context["organizations"] == ["Ministerie van BZK"]
        assert "placements" not in event.context

    def test_delete_audit_event_omits_empty_lists(self):
        """An opdracht with no rollen or opdrachtgevers logs just the name."""
        self.client.force_login(self.owner_user)
        empty = Assignment.objects.create(name="Lege opdracht", owner=self.owner_colleague, source="wies")
        empty_id = empty.id

        self.client.post(reverse("assignment-delete", args=[empty.public_id]))

        event = Event.objects.get(object_type="Assignment", action="delete", object_id=empty_id)
        assert event.context == {"name": "Lege opdracht"}

    def test_delete_redirects_to_page_behind_panel(self):
        """HX-Redirect returns to the page behind the panel, stripping the panel
        params: collega too, or the colleague panel would open over the list."""
        self.client.force_login(self.owner_user)
        response = self.client.post(
            self.url,
            headers={"HX-Current-URL": "https://testserver/medewerkers/?zoek=a&collega=5&opdracht=99"},
        )
        assert response.status_code == 200
        assert response["HX-Redirect"] == "/medewerkers/?zoek=a"

    def test_delete_redirect_falls_back_to_list_for_off_site_path(self):
        """HX-Current-URL is client controlled: a path a browser would resolve
        to another origin ("//host", "/\\host") must not become the redirect."""
        self.client.force_login(self.owner_user)
        for current in ("https://testserver//evil.example/", "https://testserver/\\evil.example/"):
            with self.subTest(current=current):
                assignment = Assignment.objects.create(name="Weg", source="wies", owner=self.owner_colleague)
                response = self.client.post(
                    reverse("assignment-delete", args=[assignment.public_id]),
                    headers={"HX-Current-URL": current},
                )
                assert response.status_code == 200
                assert response["HX-Redirect"] == reverse("assignment-list")

    def test_delete_redirect_falls_back_to_list_without_header(self):
        """Without HX-Current-URL the redirect falls back to the opdrachten-lijst."""
        self.client.force_login(self.owner_user)
        response = self.client.post(self.url)
        assert response.status_code == 200
        assert response["HX-Redirect"] == reverse("assignment-list")

    def test_get_renders_confirmation_modal(self):
        self.client.force_login(self.owner_user)
        response = self.client.get(self.url)
        assert response.status_code == 200
        self.assertContains(response, "Weet je zeker dat je opdracht &#39;Te verwijderen&#39; wilt verwijderen?")
        self.assertContains(response, "Verwijderen is permanent en niet terug te draaien.")
        self.assertContains(response, "<nldd-modal-dialog")
        self.assertContains(response, f'hx-post="{self.url}"')
        self.assertContains(response, "Verwijder opdracht")
        self.assertContains(response, "Behoud opdracht")

    def test_bdm_owner_deletes_otys_iir_assignment(self):
        self.client.force_login(self.owner_user)
        response = self.client.post(self.external_url)
        assert response.status_code == 200
        assert not Assignment.objects.filter(id=self.external_assignment.id).exists()

    def test_deleting_an_otys_assignment_says_it_returns_with_the_upload(self):
        self.client.force_login(self.owner_user)
        response = self.client.get(self.external_url)
        self.assertContains(response, "anders komt hij bij de volgende upload terug")

    def test_change_assignment_holder_cannot_delete(self):
        self.client.force_login(self.admin_user)
        response = self.client.post(self.url)
        assert response.status_code == 403
        assert Assignment.objects.filter(id=self.assignment.id).exists()

    def test_placed_consultant_cannot_delete(self):
        self.client.force_login(self.placed_user)
        response = self.client.post(self.url)
        assert response.status_code == 403
        assert Assignment.objects.filter(id=self.assignment.id).exists()

    def test_unrelated_user_cannot_delete(self):
        self.client.force_login(self.unrelated_user)
        response = self.client.post(self.url)
        assert response.status_code == 403
        assert Assignment.objects.filter(id=self.assignment.id).exists()

    def test_a_bdm_can_delete_wies_assignment(self):
        """A Business Manager can delete an assignment they don't own (#313)."""
        admin_user = grant_business_manager(
            User.objects.create_user(email="opdrachtbeheer-del@rijksoverheid.nl", first_name="O", last_name="B")
        )
        self.client.force_login(admin_user)
        assignment_id = self.assignment.id

        response = self.client.post(self.url)

        assert response.status_code == 200
        assert response["HX-Redirect"] == reverse("assignment-list")
        assert not Assignment.objects.filter(id=assignment_id).exists()

    @override_settings(STAFF_EMAILS=["staff-del@rijksoverheid.nl"])
    def test_bare_staff_member_cannot_delete_wies_assignment(self):
        """The Applicatiebeheerder (STAFF_EMAILS) alone grants no delete rights."""
        staff_user = User.objects.create_user(
            email="staff-del@rijksoverheid.nl", first_name="Staff", last_name="Member"
        )
        self.client.force_login(staff_user)
        response = self.client.post(self.url)
        assert response.status_code == 403
        assert Assignment.objects.filter(id=self.assignment.id).exists()

    def test_a_bdm_deletes_otys_iir_assignment_they_do_not_own(self):
        admin_user = grant_business_manager(
            User.objects.create_user(email="opdrachtbeheer-del@rijksoverheid.nl", first_name="O", last_name="B")
        )
        self.client.force_login(admin_user)
        response = self.client.post(self.external_url)
        assert response.status_code == 200
        assert not Assignment.objects.filter(id=self.external_assignment.id).exists()
