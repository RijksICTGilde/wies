"""Avatars of colleagues in the colour of their onderdeel."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from wies.core.models import Assignment, Colleague, Placement, Service, Suborganization
from wies.core.services.avatars import AVATAR_COLOURS, avatar_colour, suborganization_colours

User = get_user_model()


def _fill(colour: str) -> str:
    return f"--semantics-categories-{colour}-filled-background-color"


@pytest.mark.django_db
class TestSuborganizationColours:
    def test_colours_follow_creation_order_not_name(self):
        later = Suborganization.objects.create(name="Alfa")
        earlier_name_later_alphabet = Suborganization.objects.create(name="Zulu")
        colours = suborganization_colours()
        assert colours[later.id] == AVATAR_COLOURS[0]
        assert colours[earlier_name_later_alphabet.id] == AVATAR_COLOURS[1]

    def test_a_new_onderdeel_leaves_existing_colours_alone(self):
        first = Suborganization.objects.create(name="Midden")
        before = suborganization_colours()[first.id]
        Suborganization.objects.create(name="Aaa eerst op naam")
        assert suborganization_colours()[first.id] == before

    def test_colours_repeat_past_the_palette(self):
        subs = [Suborganization.objects.create(name=f"Onderdeel {i:02}") for i in range(len(AVATAR_COLOURS) + 1)]
        assert suborganization_colours()[subs[-1].id] == AVATAR_COLOURS[0]


@pytest.mark.django_db
class TestAvatarColour:
    def test_no_onderdeel_renders_nothing(self):
        assert avatar_colour({"request": None}, None) == ""

    def test_unknown_onderdeel_renders_nothing(self):
        assert avatar_colour({"request": None}, 999_999) == ""

    def test_known_onderdeel_fills_the_avatar(self):
        sub = Suborganization.objects.create(name="Rijks ICT Gilde")
        attrs = avatar_colour({"request": None}, sub.id)
        colour = suborganization_colours()[sub.id]
        assert 'color="content"' in attrs
        assert _fill(colour) in attrs
        assert f"--semantics-categories-{colour}-filled-content-color" in attrs

    def test_one_query_per_request_however_many_avatars(self):
        subs = [Suborganization.objects.create(name=f"Onderdeel {i}") for i in range(3)]
        context = {"request": RequestFactory().get("/")}
        with CaptureQueriesContext(connection) as queries:
            for sub in subs * 5:
                avatar_colour(context, sub.id)
        assert len(queries) == 1


@pytest.mark.django_db
class TestColouredAvatarsOnPages:
    @pytest.fixture(autouse=True)
    def setup(self):
        user = User.objects.create_user(email="test@rijksoverheid.nl", password="testpass123")
        self.client = Client()
        self.client.force_login(user)

        self.sub = Suborganization.objects.create(name="Digi Gilde")
        self.colour = suborganization_colours()[self.sub.id]
        today = timezone.now().date()
        assignment = Assignment.objects.create(
            name="Cloud Migratie",
            start_date=today - timedelta(days=30),
            end_date=today + timedelta(days=30),
            source="wies",
        )
        service = Service.objects.create(assignment=assignment, description="Rol", source="wies")
        self.with_sub = Colleague.objects.create(
            name="Jan de Vries", email="jan@rijksoverheid.nl", source="wies", suborganization=self.sub
        )
        self.without_sub = Colleague.objects.create(name="Piet Zonder", email="piet@rijksoverheid.nl", source="wies")
        for colleague in (self.with_sub, self.without_sub):
            Placement.objects.create(colleague=colleague, service=service, source="wies")

    def test_person_card_takes_its_onderdeel_colour(self):
        content = self.client.get(reverse("home")).content.decode()
        assert content.count(_fill(self.colour)) == 1

    def test_team_avatar_on_the_opdracht_card_takes_its_onderdeel_colour(self):
        content = self.client.get(reverse("home"), {"weergave": "opdracht"}).content.decode()
        assert content.count(_fill(self.colour)) == 1

    def test_colleague_panel_avatar_takes_its_onderdeel_colour(self):
        # A full page load with ?collega= opens the panel next to the cards.
        content = self.client.get(reverse("home"), {"collega": self.with_sub.public_id}).content.decode()
        assert content.count(_fill(self.colour)) == 2
