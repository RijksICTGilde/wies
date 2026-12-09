from django.contrib.auth.models import Group
from django.test import TestCase

from wies.core.roles import ROLE_BUSINESS_MANAGER, ROLE_CONSULTANT, ROLE_USER_ADMIN
from wies.core.services.users import create_users_from_csv

USER_HEADERS = "first_name,last_name,email"


def _user_csv(first_name="John"):
    return USER_HEADERS + "\n" + f"{first_name},Doe,john@rijksoverheid.nl"


class UserCsvImportGracefulErrorTests(TestCase):
    """A malformed user-CSV must produce a graceful error result, never an
    uncaught exception (which surfaces as a 500)."""

    def setUp(self):
        Group.objects.get_or_create(name=ROLE_USER_ADMIN)
        Group.objects.get_or_create(name=ROLE_CONSULTANT)
        Group.objects.get_or_create(name=ROLE_BUSINESS_MANAGER)

    def test_value_longer_than_the_column_returns_graceful_error(self):
        # User.first_name is max_length=150; a longer value would raise a DataError
        # at the database instead of a handled error.
        result = create_users_from_csv(None, _user_csv(first_name="x" * 300))

        assert result["success"] is False
        assert result["errors"]

    def test_valid_csv_still_imports(self):
        result = create_users_from_csv(None, _user_csv())

        assert result["success"] is True
        assert result["users_created"] == 1


class CsvImportRenamedColumnTests(TestCase):
    """A file with a pre-rename "brand" header must fail with the new name, not
    import every row without its suborganization and still report success."""

    def test_user_import_rejects_old_brand_column(self):
        csv_content = "first_name,last_name,email,Brand\nJohn,Doe,john@rijksoverheid.nl,Rijks ICT Gilde"

        result = create_users_from_csv(None, csv_content)

        assert result["success"] is False
        assert result["users_created"] == 0
        assert result["errors"] == ["De kolom 'Brand' heet nu 'suborganization'. Pas de kopregel van je bestand aan."]
