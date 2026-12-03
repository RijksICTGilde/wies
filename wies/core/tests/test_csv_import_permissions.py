"""Permission gate on the user CSV import.

It creates records in bulk, so losing the decorator is worth catching. The opdracht
import's gate is tested in ``test_assignment_import``.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase
from django.urls import reverse

User = get_user_model()


class CsvImportPermissionTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            email="noimport@rijksoverheid.nl",
            first_name="No",
            last_name="Import",
        )
        # A permission that grants no import right, so the user is authenticated
        # but unauthorised rather than anonymous.
        self.user.user_permissions.add(Permission.objects.get(codename="view_labelcategory"))
        self.client.force_login(self.user)

    def test_user_import_requires_add_user(self):
        response = self.client.get(reverse("user-import-csv"))
        assert response.status_code == 403

    def test_user_import_post_creates_nothing_without_permission(self):
        before = User.objects.count()
        response = self.client.post(reverse("user-import-csv"))
        assert response.status_code == 403
        assert User.objects.count() == before
