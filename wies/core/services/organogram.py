"""The organisatie weergave of "Wie zit waar?": colleagues in their opdrachtgever's org tree."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from wies.core.models import Colleague, OrganizationUnit, Placement
from wies.core.services.organizations import NESTED_ORG_TYPES, ORG_TYPE_PLURAL

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

# What nldd-avatar shows of its initials before it cuts them off.
MAX_AVATAR_INITIALS = 3


@dataclass
class OrgMember:
    name: str
    roles: list[str]
    panel_url: str


@dataclass
class OrgNode:
    # None is the bucket for opdrachten without an opdrachtgever.
    unit: OrganizationUnit | None
    members: list[OrgMember] = field(default_factory=list)
    children: list[OrgNode] = field(default_factory=list)
    colleague_ids: set[int] = field(default_factory=set)
    # Set for the overview by group_into_sections: sm, md, lg or xl.
    tile_size: str = "sm"

    @property
    def name(self) -> str:
        if self.unit is None:
            return "Zonder opdrachtgever"
        return self.unit.name

    @property
    def avatar_initials(self) -> str:
        """The abbreviation for the organisation avatar, or "" for its building icon.

        The avatar cuts initials off after three characters ("JenV" read "Jen"),
        so a longer one is cut down to its capitals ("JV") or left out. A
        gemeente's abbreviation is its own name ("Gemeente Ede" → "Ede"), which
        is no acronym.
        """
        if self.unit is None:
            return ""
        abbreviation = self.unit.abbreviation
        if abbreviation in self.unit.name.split():
            return ""
        if len(abbreviation) > MAX_AVATAR_INITIALS:
            abbreviation = "".join(char for char in abbreviation if char.isupper())
        return abbreviation if len(abbreviation) <= MAX_AVATAR_INITIALS else ""

    @property
    def colleague_count(self) -> int:
        """Distinct colleagues in this unit and everything below it."""
        return len(self.colleague_ids)


@dataclass
class OrgSection:
    label: str
    roots: list[OrgNode]

    @property
    def colleague_count(self) -> int:
        return len(set().union(*(root.colleague_ids for root in self.roots)))


def _nests_under_ministry(unit: OrganizationUnit) -> bool:
    # Same rule as resolve_related_ministry, so the tree matches the opdrachtgever picker.
    return (
        unit.parent_id is None
        and bool(unit.related_ministry_tooi)
        and unit.main_type is not None
        and unit.main_type.name in NESTED_ORG_TYPES
    )


def _load_with_ancestors(unit_ids: set[int]) -> tuple[dict[int, OrganizationUnit], dict[int, int | None]]:
    """The units plus every ancestor, and each unit's parent in the tree.

    One query per level: org trees are a handful of levels deep.
    """
    units: dict[int, OrganizationUnit] = {}
    parent_of: dict[int, int | None] = {}
    pending = set(unit_ids)
    while pending:
        fetched = list(OrganizationUnit.objects.filter(id__in=pending).select_related("main_type"))
        units.update((unit.id, unit) for unit in fetched)
        nested_toois = {unit.related_ministry_tooi for unit in fetched if _nests_under_ministry(unit)}
        ministry_ids = dict(
            OrganizationUnit.objects.filter(tooi_identifier__in=nested_toois).values_list("tooi_identifier", "id")
        )
        for unit in fetched:
            ministry_id = ministry_ids.get(unit.related_ministry_tooi) if _nests_under_ministry(unit) else None
            parent_of[unit.id] = unit.parent_id or (ministry_id if ministry_id != unit.id else None)
        pending = {parent for parent in parent_of.values() if parent is not None and parent not in units}
    return units, parent_of


def _sort_and_count(node: OrgNode) -> set[int]:
    node.members.sort(key=lambda member: member.name.casefold())
    node.children.sort(key=lambda child: child.name.casefold())
    for child in node.children:
        node.colleague_ids |= _sort_and_count(child)
    return node.colleague_ids


def build_organogram(placements: Iterable[Placement], panel_url: Callable[[Colleague], str]) -> list[OrgNode]:
    """The org tree pruned to the units where someone is placed, with those colleagues.

    A colleague sits at the opdrachtgever of each opdracht they are placed on: the
    primary one, else the first involved party (``sorted_clients`` puts primary
    first). Expects placements from the "Wie zit waar?" queryset, which prefetches
    ``sorted_clients``.
    """
    roles_by_unit: dict[int | None, dict[Colleague, list[str]]] = {}
    for placement in placements:
        clients = getattr(placement.service.assignment, "sorted_clients", [])
        unit_id = clients[0].organization_id if clients else None
        roles = roles_by_unit.setdefault(unit_id, {}).setdefault(placement.colleague, [])
        skill = placement.service.skill
        if skill and skill.name not in roles:
            roles.append(skill.name)

    units, parent_of = _load_with_ancestors({unit_id for unit_id in roles_by_unit if unit_id is not None})
    nodes: dict[int | None, OrgNode] = {unit_id: OrgNode(unit) for unit_id, unit in units.items()}
    if None in roles_by_unit:
        nodes[None] = OrgNode(None)

    for unit_id, roles_by_colleague in roles_by_unit.items():
        node = nodes[unit_id]
        for colleague, roles in roles_by_colleague.items():
            node.members.append(OrgMember(colleague.name, roles, panel_url(colleague)))
            node.colleague_ids.add(colleague.id)

    roots = []
    for unit_id, node in nodes.items():
        parent = parent_of.get(unit_id) if unit_id is not None else None
        if parent is None:
            roots.append(node)
        else:
            nodes[parent].children.append(node)

    for root in roots:
        _sort_and_count(root)
    # Unknown opdrachtgever last: it is the odd one out, not an organisation.
    return sorted(roots, key=lambda root: (root.unit is None, root.name.casefold()))


def group_into_sections(roots: list[OrgNode]) -> list[OrgSection]:
    """The roots of the overview per main type, as the opdrachtgever picker folds them.

    Largest section first and largest organisation first within it, unlike the
    picker's alphabet: nearly everyone works
    for a ministry, and "Ministeries" would otherwise come after "Agentschappen".
    Roots without a type and opdrachten without an opdrachtgever close the list.
    """
    largest = max(root.colleague_count for root in roots)
    by_label: dict[str, list[OrgNode]] = {}
    for root in roots:
        root.tile_size = tile_size(root.colleague_count, largest)
        if root.unit is None:
            label = root.name
        elif root.unit.main_type is None:
            label = "Overige organisaties"
        else:
            label = ORG_TYPE_PLURAL.get(root.unit.main_type.name, root.unit.main_type.name)
        by_label.setdefault(label, []).append(root)
    sections = [
        OrgSection(label, sorted(section_roots, key=lambda root: (-root.colleague_count, root.name.casefold())))
        for label, section_roots in by_label.items()
    ]
    closing = {"Overige organisaties", "Zonder opdrachtgever"}
    return sorted(
        sections,
        key=lambda section: (
            section.label in closing,
            section.label == "Zonder opdrachtgever",
            -section.colleague_count,
            section.label,
        ),
    )


def tile_size(count: int, largest: int) -> str:
    """The tile size in the overview, by share of the largest organisation.

    Four steps rather than an exact area: the grid fills in around fixed spans,
    and a 1-person tile must still hold its name.
    """
    share = count / largest
    if share >= 0.6:  # noqa: PLR2004 (magic value) — the step boundaries are the design, named only here
        return "xl"
    if share >= 0.25:  # noqa: PLR2004 (magic value) — see above
        return "lg"
    if share >= 0.08:  # noqa: PLR2004 (magic value) — see above
        return "md"
    return "sm"
