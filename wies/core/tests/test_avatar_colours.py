"""Avatars of colleagues in the colour of their onderdeel."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from wies.core.forms import SuborganizationForm
from wies.core.models import Assignment, Colleague, Placement, Service, Suborganization
from wies.core.services.avatars import avatar_colour, colour_css, onderdeel_tag_colour, suborganization_colours

User = get_user_model()


def _fill(colour: str) -> str:
    return f"--primitives-color-reference-{colour}"


def _avatar(colour: str) -> str:
    return f"--context-content-color: var({_fill(colour)})"


@pytest.mark.django_db
class TestSuborganizationColours:
    def test_only_onderdelen_with_a_chosen_colour(self):
        chosen = Suborganization.objects.create(name="Digi Gilde", colour="paars")
        without = Suborganization.objects.create(name="Intercoach")
        colours = suborganization_colours()
        assert colours == {chosen.id: "paars"}
        assert without.id not in colours


@pytest.mark.django_db
class TestAvatarColour:
    def test_no_onderdeel_renders_nothing(self):
        assert avatar_colour({"request": None}, None) == ""

    def test_unknown_onderdeel_renders_nothing(self):
        assert avatar_colour({"request": None}, 999_999) == ""

    def test_known_onderdeel_fills_the_avatar(self):
        sub = Suborganization.objects.create(name="Rijks ICT Gilde", colour="paars")
        attrs = avatar_colour({"request": None}, sub.id)
        assert 'color="content"' in attrs
        assert _fill("paars") in attrs
        assert "--semantics-content-contrast-color: white" in attrs

    def test_a_tint_is_its_reference_colour_half_white(self):
        assert colour_css("lichtpaars") == "color-mix(in srgb, var(--primitives-color-reference-paars) 50%, white)"

    def test_no_colour_is_the_grey_of_a_plain_avatar(self):
        assert colour_css("") == colour_css(None)
        assert "--primitives-color-neutral-100" in colour_css(None)

    def test_a_tint_gets_black_initials(self):
        sub = Suborganization.objects.create(name="Intercoach", colour="lichtpaars")
        attrs = avatar_colour({"request": None}, sub.id)
        assert colour_css("lichtpaars") in attrs
        assert "--semantics-content-contrast-color: black" in attrs

    def test_a_tinted_tag_takes_its_base_colour(self):
        sub = Suborganization.objects.create(name="Intercoach", colour="lichtpaars")
        assert onderdeel_tag_colour({"request": None}, sub.id) == "paars"

    def test_light_colours_get_black_initials(self):
        sub = Suborganization.objects.create(name="Intercoach", colour="geel")
        assert "--semantics-content-contrast-color: black" in avatar_colour({"request": None}, sub.id)

    def test_onderdeel_without_a_colour_keeps_the_neutral_avatar(self):
        sub = Suborganization.objects.create(name="Intercoach")
        assert avatar_colour({"request": None}, sub.id) == ""

    def test_tag_takes_the_onderdeel_colour(self):
        sub = Suborganization.objects.create(name="Digi Gilde", colour="paars")
        assert onderdeel_tag_colour({"request": None}, sub.id) == "paars"

    def test_tag_of_an_onderdeel_without_a_colour_is_neutral(self):
        sub = Suborganization.objects.create(name="Intercoach")
        assert onderdeel_tag_colour({"request": None}, sub.id) == "neutral"

    def test_tag_without_onderdeel_is_neutral(self):
        assert onderdeel_tag_colour({"request": None}, None) == "neutral"

    def test_one_query_per_request_however_many_avatars(self):
        subs = [Suborganization.objects.create(name=f"Onderdeel {i}", colour="paars") for i in range(3)]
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

        self.colour = "paars"
        self.sub = Suborganization.objects.create(name="Digi Gilde", colour=self.colour)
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
        assert content.count(_avatar(self.colour)) == 1

    def test_team_avatar_on_the_opdracht_card_takes_its_onderdeel_colour(self):
        content = self.client.get(reverse("home"), {"weergave": "opdracht"}).content.decode()
        assert content.count(_avatar(self.colour)) == 1

    def test_colleague_panel_avatar_takes_its_onderdeel_colour(self):
        # A full page load with ?collega= opens the panel next to the cards.
        content = self.client.get(reverse("home"), {"collega": self.with_sub.public_id}).content.decode()
        assert content.count(_avatar(self.colour)) == 2

    def test_onderdeel_filter_shows_the_colour_as_legend(self):
        content = self.client.get(reverse("home")).content.decode()
        assert 'class="onderdeel-colour"' in content
        assert f'style="background-color: var({_fill(self.colour)})"' in content


@pytest.mark.django_db
class TestSuborganizationColourForm:
    def test_saves_the_chosen_colour(self):
        form = SuborganizationForm(data={"name": "Digi Gilde", "colour": "paars"})
        assert form.is_valid(), form.errors
        assert form.save().colour == "paars"

    def test_geen_kleur_saves_no_colour(self):
        sub = Suborganization.objects.create(name="Digi Gilde", colour="paars")
        form = SuborganizationForm(data={"name": "Digi Gilde", "colour": "geen"}, instance=sub)
        assert form.is_valid(), form.errors
        assert form.save().colour == ""

    def test_rejects_an_unknown_colour(self):
        form = SuborganizationForm(data={"name": "Digi Gilde", "colour": "turquoise"})
        assert not form.is_valid()
        assert "colour" in form.errors

    def test_a_colour_in_use_names_its_onderdeel(self):
        Suborganization.objects.create(name="Rijksconsultants", colour="oranje")
        labels = dict(SuborganizationForm().fields["colour"].choices)
        assert labels["oranje"] == "Oranje (nu bij Rijksconsultants)"
        assert labels["geen"] == "Geen kleur"
