from unittest.mock import Mock, patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import RequestFactory, TestCase

from wies.core.errors import SuborganizationNotFoundError
from wies.core.models import Colleague, Event, Suborganization
from wies.core.roles import ROLE_BUSINESS_MANAGER, ROLE_CONSULTANT, ROLE_USER_ADMIN, role_label
from wies.core.services.sync import sync_all_otys_iir_records
from wies.core.services.users import create_users_from_csv

User = get_user_model()


class DataImportIntegrationTest(TestCase):
    """High-level integration tests for CSV imports and OTYS sync with suborganization assignment"""

    def setUp(self):
        """Create necessary groups for CSV import tests"""
        Group.objects.get_or_create(name=ROLE_USER_ADMIN)
        Group.objects.get_or_create(name=ROLE_CONSULTANT)
        Group.objects.get_or_create(name=ROLE_BUSINESS_MANAGER)

    def test_csv_user_import_with_suborganization_assigns_existing_suborganizations(self):
        """Test: CSV with suborganization column assigns each user's (pre-existing) suborganization"""
        rig_suborg = Suborganization.objects.create(name="Rijks ICT Gilde")
        rc_suborg = Suborganization.objects.create(name="Rijksconsultants")

        csv_content = (
            f"first_name,last_name,email,suborganization,{role_label(ROLE_USER_ADMIN)},{role_label(ROLE_CONSULTANT)},Business Manager\n"
            "John,Doe,john@rijksoverheid.nl,Rijks ICT Gilde,y,n,n\n"
            "Jane,Smith,jane@rijksoverheid.nl,Rijksconsultants,n,y,n\n"
            "Bob,Johnson,bob@rijksoverheid.nl,Rijks ICT Gilde,n,n,y"
        )

        result = create_users_from_csv(None, csv_content)

        # Verify import success
        assert result["success"]
        assert result["users_created"] == 3
        # No new suborganizations created — suborganizations are looked up, never created.
        assert Suborganization.objects.count() == 2

        # Verify users' linked colleagues have correct suborganization
        john = User.objects.get(email="john@rijksoverheid.nl")
        assert john.colleague.suborganization == rig_suborg

        jane = User.objects.get(email="jane@rijksoverheid.nl")
        assert jane.colleague.suborganization == rc_suborg

        bob = User.objects.get(email="bob@rijksoverheid.nl")
        assert bob.colleague.suborganization == rig_suborg

    def test_csv_user_import_unknown_suborganization_rejects_whole_import(self):
        """Test: an unknown suborganization fails the entire import; nothing is written"""
        Suborganization.objects.create(name="Rijks ICT Gilde")

        csv_content = """first_name,last_name,email,suborganization
John,Doe,john@rijksoverheid.nl,Rijks ICT Gilde
Jane,Smith,jane@rijksoverheid.nl,Onbekend Merk"""

        result = create_users_from_csv(None, csv_content)

        assert not result["success"]
        assert result["users_created"] == 0
        assert any("Onbekend Merk" in error for error in result["errors"])
        # All-or-nothing: even the valid row's user is not created.
        assert not User.objects.filter(email="john@rijksoverheid.nl").exists()
        assert Suborganization.objects.count() == 1  # no new suborganization created

    def test_csv_user_import_suborganization_matches_case_insensitively(self):
        """Test: a differently-cased suborganization resolves to the existing suborganization (no duplicate)"""
        rig_suborg = Suborganization.objects.create(name="Rijks ICT Gilde")

        csv_content = """first_name,last_name,email,suborganization
John,Doe,john@rijksoverheid.nl,rijks ict gilde"""

        result = create_users_from_csv(None, csv_content)

        assert result["success"]
        assert result["users_created"] == 1
        assert Suborganization.objects.count() == 1
        john = User.objects.get(email="john@rijksoverheid.nl")
        assert john.colleague.suborganization == rig_suborg

    def test_csv_user_import_logs_ip_and_user_agent(self):
        """When a request is passed, each imported user's create event records the
        client IP + User-Agent (BIO device logging), matching the assignment import."""
        request = RequestFactory().post(
            "/",
            HTTP_USER_AGENT="Mozilla/5.0 (CSV importer)",
            REMOTE_ADDR="203.0.113.7",
        )

        csv_content = """first_name,last_name,email,suborganization
Ivy,Import,ivy@rijksoverheid.nl,"""

        result = create_users_from_csv(None, csv_content, request=request)

        assert result["success"]
        assert result["users_created"] == 1

        ivy = User.objects.get(email="ivy@rijksoverheid.nl")
        event = Event.objects.get(object_type="User", action="create", object_id=ivy.id)
        assert event.ip == "203.0.113.7"
        assert event.user_agent == "Mozilla/5.0 (CSV importer)"

    def test_csv_user_import_without_request_leaves_ip_and_user_agent_empty(self):
        """Without a request, the create event still records but has no IP/User-Agent."""
        csv_content = """first_name,last_name,email,suborganization
Noreq,User,noreq@rijksoverheid.nl,"""

        result = create_users_from_csv(None, csv_content)

        assert result["success"]
        noreq = User.objects.get(email="noreq@rijksoverheid.nl")
        event = Event.objects.get(object_type="User", action="create", object_id=noreq.id)
        assert event.ip is None
        assert event.user_agent == ""

    def test_csv_user_import_without_suborganization_creates_users_without_suborganization(self):
        """Test: CSV without suborganization column or empty suborganization creates users with no suborganization"""
        csv_content = """first_name,last_name,email,suborganization
Alice,Wonder,alice@rijksoverheid.nl,
Charlie,Brown,charlie@rijksoverheid.nl,"""

        result = create_users_from_csv(None, csv_content)

        assert result["success"]
        assert result["users_created"] == 2

        # Verify colleagues have no suborganization assigned
        alice = User.objects.get(email="alice@rijksoverheid.nl")
        assert alice.colleague.suborganization is None

        charlie = User.objects.get(email="charlie@rijksoverheid.nl")
        assert charlie.colleague.suborganization is None

    def test_csv_user_import_reuses_existing_suborganization(self):
        """Test: Importing multiple users with same suborganization reuses existing suborganization"""
        # Pre-create the suborganization
        existing_suborg = Suborganization.objects.create(name="Pre-existing Brand")

        csv_content = """first_name,last_name,email,suborganization
User,One,user1@rijksoverheid.nl,Pre-existing Brand
User,Two,user2@rijksoverheid.nl,Pre-existing Brand
User,Three,user3@rijksoverheid.nl,Pre-existing Brand"""

        result = create_users_from_csv(None, csv_content)

        assert result["success"]
        assert result["users_created"] == 3

        # Verify only one suborganization exists with that name
        assert Suborganization.objects.filter(name="Pre-existing Brand").count() == 1

        # Verify all users' linked colleagues have the same suborganization
        user1 = User.objects.get(email="user1@rijksoverheid.nl")
        user2 = User.objects.get(email="user2@rijksoverheid.nl")
        user3 = User.objects.get(email="user3@rijksoverheid.nl")

        assert user1.colleague.suborganization == existing_suborg
        assert user2.colleague.suborganization == existing_suborg
        assert user3.colleague.suborganization == existing_suborg

    def test_csv_user_import_duplicate_email_handling(self):
        """Test: Re-importing user with existing email skips and warns"""
        Suborganization.objects.create(name="Brand A")
        Suborganization.objects.create(name="Brand B")

        # First import
        csv_content1 = """first_name,last_name,email,suborganization
Original,Name,duplicate@rijksoverheid.nl,Brand A"""

        result1 = create_users_from_csv(None, csv_content1)
        assert result1["success"]
        assert result1["users_created"] == 1

        # Second import with same email
        csv_content2 = """first_name,last_name,email,suborganization
Different,Name,duplicate@rijksoverheid.nl,Brand B"""

        result2 = create_users_from_csv(None, csv_content2)
        assert result2["success"]
        assert result2["users_created"] == 0
        assert "duplicate@rijksoverheid.nl" in result2["errors"][0]

        # Verify original user unchanged
        user = User.objects.get(email="duplicate@rijksoverheid.nl")
        assert user.first_name == "Original"
        assert user.last_name == "Name"

    @patch("wies.core.services.sync.OTYSAPI")
    def test_otys_sync_assigns_i_interim_rijk_suborganization(self, mock_otys_api):
        """Test: OTYS sync assigns the (pre-existing) I-Interim Rijk suborganization to synced colleagues"""
        Suborganization.objects.create(name="I-Interim Rijk")

        # Mock OTYS API responses
        mock_api_instance = Mock()
        mock_otys_api.return_value.__enter__.return_value = mock_api_instance

        mock_api_instance.get_candidate_list.return_value = {
            "listOutput": [
                {
                    "uid": "12345",
                    "Person": {"firstName": "Jane", "lastName": "Doe", "infix": "", "emailPrimary": "jane@otys.com"},
                },
                {
                    "uid": "67890",
                    "Person": {
                        "firstName": "John",
                        "lastName": "Smith",
                        "infix": "van",
                        "emailPrimary": "john@otys.com",
                    },
                },
            ]
        }

        mock_api_instance.get_vacancy_list.return_value = {"listOutput": []}

        # Run sync
        with patch("wies.core.services.sync.settings") as mock_settings:
            mock_settings.OTYS_API_KEY = "test_key"
            mock_settings.OTYS_URL = "https://test.otys.com"
            result = sync_all_otys_iir_records()

        assert result["candidates_synced"] == 2

        iir_suborg = Suborganization.objects.get(name="I-Interim Rijk")

        # Verify both colleagues have the suborganization
        jane = Colleague.objects.get(source_id="12345", source="otys_iir")
        assert jane.suborganization == iir_suborg
        assert jane.name == "Jane Doe"

        john = Colleague.objects.get(source_id="67890", source="otys_iir")
        assert john.suborganization == iir_suborg
        assert john.name == "John van Smith"

    @patch("wies.core.services.sync.OTYSAPI")
    def test_otys_sync_idempotency_keeps_single_suborganization(self, mock_otys_api):
        """Test: Re-syncing OTYS data keeps the I-Interim Rijk suborganization (no duplicate suborganizations)"""
        iir_suborg = Suborganization.objects.create(name="I-Interim Rijk")

        colleague = Colleague.objects.create(
            name="Existing OTYS User",
            source_id="99999",
            source="otys_iir",
            email="existing@otys.com",
            suborganization=iir_suborg,
        )

        # Mock OTYS API to return the same colleague
        mock_api_instance = Mock()
        mock_otys_api.return_value.__enter__.return_value = mock_api_instance

        mock_api_instance.get_candidate_list.return_value = {
            "listOutput": [
                {
                    "uid": "99999",
                    "Person": {
                        "firstName": "Existing OTYS",
                        "lastName": "User",
                        "infix": "",
                        "emailPrimary": "existing@otys.com",
                    },
                }
            ]
        }

        mock_api_instance.get_vacancy_list.return_value = {"listOutput": []}

        # Run sync again
        with patch("wies.core.services.sync.settings") as mock_settings:
            mock_settings.OTYS_API_KEY = "test_key"
            mock_settings.OTYS_URL = "https://test.otys.com"
            result = sync_all_otys_iir_records()

        assert result["candidates_synced"] == 1

        # Verify colleague still has the same suborganization and only one suborganization row exists
        colleague.refresh_from_db()
        assert colleague.suborganization == iir_suborg
        assert Suborganization.objects.filter(name="I-Interim Rijk").count() == 1

    @patch("wies.core.services.sync.OTYSAPI")
    def test_otys_sync_missing_seed_raises(self, mock_otys_api):
        """Test: OTYS sync fails clearly when the I-Interim Rijk suborganization is not seeded"""
        mock_api_instance = Mock()
        mock_otys_api.return_value.__enter__.return_value = mock_api_instance
        mock_api_instance.get_candidate_list.return_value = {"listOutput": []}
        mock_api_instance.get_vacancy_list.return_value = {"listOutput": []}

        with patch("wies.core.services.sync.settings") as mock_settings:
            mock_settings.OTYS_API_KEY = "test_key"
            mock_settings.OTYS_URL = "https://test.otys.com"
            with pytest.raises(SuborganizationNotFoundError):
                sync_all_otys_iir_records()
