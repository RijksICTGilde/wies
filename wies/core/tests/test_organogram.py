"""Tests for the organisatie weergave of "Wie zit waar?": colleagues in the org tree."""

import html as html_module
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from wies.core.models import (
    Assignment,
    AssignmentOrganizationUnit,
    Colleague,
    OrganizationType,
    OrganizationUnit,
    Placement,
    Service,
    Skill,
)
from wies.core.services.organogram import OrgNode, tile_size

User = get_user_model()


def _make_colleague(name):
    return Colleague.objects.create(
        name=name, email=f"{name.replace(' ', '.').lower()}@rijksoverheid.nl", source="wies"
    )


def _place(colleague, organization=None, *, skill=None, start_offset=-30, role="PRIMARY"):
    today = timezone.now().date()
    assignment = Assignment.objects.create(
        name=f"Opdracht van {colleague.name}",
        start_date=today + timedelta(days=start_offset),
        end_date=today + timedelta(days=start_offset + 60),
        source="wies",
    )
    if organization:
        AssignmentOrganizationUnit.objects.create(assignment=assignment, organization=organization, role=role)
    service = Service.objects.create(assignment=assignment, skill=skill, source="wies")
    return Placement.objects.create(colleague=colleague, service=service, source="wies")


def _names(nodes):
    return [node.name for node in nodes]


@pytest.mark.django_db
class TestOrganogramView:
    @pytest.fixture(autouse=True)
    def setup(self):
        user = User.objects.create_user(email="test@rijksoverheid.nl", password="testpass123")
        self.client = Client()
        self.client.force_login(user)

        self.ministry = OrganizationUnit.objects.create(
            name="Binnenlandse Zaken", tooi_identifier="https://identifier.overheid.nl/tooi/id/ministerie/mnre1034"
        )
        self.dg = OrganizationUnit.objects.create(name="DG Digitalisering", parent=self.ministry)
        self.directie = OrganizationUnit.objects.create(name="Directie Digitale Overheid", parent=self.dg)
        OrganizationUnit.objects.create(name="Directie Zonder Collega's", parent=self.dg)

    def _tree(self, **params):
        response = self.client.get(reverse("home"), {"weergave": "organisatie", **params})
        assert response.status_code == 200
        return response

    def test_colleague_sits_at_the_opdrachtgever_under_its_ancestors(self):
        _place(_make_colleague("Jan de Vries"), self.directie, skill=Skill.objects.create(name="Ontwikkelaar"))

        tree = self._tree().context_data["org_tree"]

        assert _names(tree) == ["Binnenlandse Zaken"]
        assert _names(tree[0].children) == ["DG Digitalisering"]
        directie = tree[0].children[0].children[0]
        assert directie.name == "Directie Digitale Overheid"
        assert [(m.name, m.roles) for m in directie.members] == [("Jan de Vries", ["Ontwikkelaar"])]

    def test_units_without_colleagues_are_pruned(self):
        _place(_make_colleague("Jan de Vries"), self.directie)

        dg = self._tree().context_data["org_tree"][0].children[0]

        assert _names(dg.children) == ["Directie Digitale Overheid"]

    def test_count_is_distinct_colleagues_in_the_subtree(self):
        jan = _make_colleague("Jan de Vries")
        _place(jan, self.directie)
        _place(jan, self.dg)
        _place(_make_colleague("Piet Bos"), self.dg)

        response = self._tree()
        ministry = response.context_data["org_tree"][0]

        assert ministry.colleague_count == 2
        assert response.context_data["org_colleague_count"] == 2

    def test_involved_party_counts_when_there_is_no_primary(self):
        _place(_make_colleague("Jan de Vries"), self.directie, role="INVOLVED")

        assert _names(self._tree().context_data["org_tree"]) == ["Binnenlandse Zaken"]

    def test_opdracht_without_opdrachtgever_goes_last(self):
        _place(_make_colleague("Jan de Vries"))
        _place(_make_colleague("Piet Bos"), self.directie)

        assert _names(self._tree().context_data["org_tree"]) == ["Binnenlandse Zaken", "Zonder opdrachtgever"]

    def test_agentschap_nests_under_its_ministry(self):
        agentschap_type = OrganizationType.objects.create(name="Agentschap", label="Agentschap")
        logius = OrganizationUnit.objects.create(
            name="Logius", main_type=agentschap_type, related_ministry_tooi=self.ministry.tooi_identifier
        )
        _place(_make_colleague("Jan de Vries"), logius)

        tree = self._tree().context_data["org_tree"]

        assert _names(tree) == ["Binnenlandse Zaken"]
        assert _names(tree[0].children) == ["Logius"]

    def test_only_active_placements(self):
        _place(_make_colleague("Jan de Vries"), self.directie, start_offset=10)

        response = self._tree()

        assert response.context_data["org_tree"] == []
        assert "Geen collega's gevonden" in html_module.unescape(response.content.decode())

    def test_filters_apply(self):
        developer = Skill.objects.create(name="Ontwikkelaar")
        _place(_make_colleague("Jan de Vries"), self.directie, skill=developer)
        _place(_make_colleague("Piet Bos"), self.directie, skill=Skill.objects.create(name="Jurist"))

        tree = self._tree(rol=str(developer.public_id)).context_data["org_tree"]

        members = tree[0].children[0].children[0].members
        assert [m.name for m in members] == ["Jan de Vries"]

    def test_tree_is_not_paginated(self):
        for i in range(61):
            _place(_make_colleague(f"Collega {i:02}"), self.directie)

        response = self._tree()

        assert response.context_data["next_page_url"] is None
        assert response.context_data["org_tree"][0].colleague_count == 61

    def test_name_opens_the_colleague_panel(self):
        colleague = _make_colleague("Jan de Vries")
        _place(colleague, self.directie)

        html = self._tree().content.decode()

        assert f"collega={colleague.public_id}" in html
        assert "<h4>Directie Digitale Overheid</h4>" in html
        assert 'accessible-label="Jan de Vries"' in html

    def test_sort_control_is_hidden(self):
        _place(_make_colleague("Jan de Vries"), self.directie)

        assert self._tree().context_data["sort_options"] == []


@pytest.mark.django_db
class TestOrganogramOverview:
    """More than one organisation: tiles per main type, zoom in via the org filter."""

    @pytest.fixture(autouse=True)
    def setup(self):
        user = User.objects.create_user(email="test@rijksoverheid.nl", password="testpass123")
        self.client = Client()
        self.client.force_login(user)
        ministerie = OrganizationType.objects.create(name="Ministerie", label="Ministerie")
        gemeente = OrganizationType.objects.create(name="Gemeente", label="Gemeente")
        stichting = OrganizationType.objects.create(name="Overheidsstichting of -vereniging", label="Stichting")
        self.bzk = OrganizationUnit.objects.create(name="Binnenlandse Zaken", main_type=ministerie)
        _place(_make_colleague("Jan de Vries"), self.bzk)
        _place(_make_colleague("Joke Groen"), self.bzk)
        _place(_make_colleague("Piet Bos"), OrganizationUnit.objects.create(name="Gemeente Ede", main_type=gemeente))
        _place(_make_colleague("Ans Smit"), OrganizationUnit.objects.create(name="Stichting X", main_type=stichting))
        _place(_make_colleague("Kees Klein"))

    def test_sections_follow_the_main_type_largest_first(self):
        response = self.client.get(reverse("home"), {"weergave": "organisatie"})

        sections = response.context_data["org_sections"]
        assert [s.label for s in sections] == [
            "Ministeries",
            "Gemeenten",
            "Overheidsstichtingen of -verenigingen",
            "Zonder opdrachtgever",
        ]
        assert _names(sections[0].roots) == ["Binnenlandse Zaken"]

    def test_tile_links_to_the_organisation(self):
        html = self.client.get(reverse("home"), {"weergave": "organisatie"}).content.decode()

        assert f"org={self.bzk.public_id}" in html

    def test_one_organisation_shows_the_tree(self):
        response = self.client.get(reverse("home"), {"weergave": "organisatie", "org": str(self.bzk.public_id)})

        assert "org_sections" not in response.context_data
        assert _names(response.context_data["org_tree"]) == ["Binnenlandse Zaken"]


@pytest.mark.parametrize(
    ("name", "abbreviations", "expected"),
    [
        ("Binnenlandse Zaken en Koninkrijksrelaties", ["BZK"], "BZK"),
        ("Financiën", ["Fin"], "Fin"),
        ("Justitie en Veiligheid", ["JenV"], "JV"),
        ("Landbouw, Visserij, Voedselzekerheid en Natuur", ["LVVN"], ""),
        ("Gemeente Ede", ["Ede"], ""),
        ("Stichting X", [], ""),
    ],
)
def test_avatar_initials(name, abbreviations, expected):
    node = OrgNode(OrganizationUnit(name=name, abbreviations=abbreviations))
    assert node.avatar_initials == expected


@pytest.mark.parametrize(
    ("count", "expected"),
    [(160, "xl"), (96, "xl"), (64, "lg"), (40, "lg"), (13, "md"), (12, "sm"), (1, "sm")],
)
def test_tile_size_follows_the_share_of_the_largest(count, expected):
    assert tile_size(count, 160) == expected
