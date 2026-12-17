"""All permission rules for the wies app.

Open this file to see who can do what: every ``rule(...)`` below is both the
right that is enforced and the row the role matrix (``/beheer/rollen/``) prints.
The vocabulary and the evaluation live in ``wies/core/permission_engine.py``.

Imported in ``wies.core.apps.CoreConfig.ready`` so registrations happen
at startup.
"""

from __future__ import annotations

from wies.core.editables import (
    AssignmentEditables,
    ServiceEditables,
    UserEditables,
)
from wies.core.models import AccessRequest, Assignment, Colleague, ContractPeriod, Placement, Service
from wies.core.permission_engine import (
    OWN,
    PLACED,
    PLACED_ON_SERVICE,
    SELF,
    WIES_SOURCED,
    Anyone,
    Grant,
    Role,
    Verb,
    has_permission,
    rule,
)
from wies.core.roles import (
    ROLE_BUSINESS_MANAGER,
    ROLE_USER_ADMIN,
)
from wies.rijksauth.models import User

READ = Verb.READ
UPDATE = Verb.UPDATE
DELETE = Verb.DELETE

# --- Whole-object UPDATE rules ----------------------------------------------

rule(
    UPDATE,
    Assignment,
    label="Opdracht wijzigen",
    requires=WIES_SOURCED,
    grants=[
        Grant(Role(ROLE_BUSINESS_MANAGER)),
    ],
)

rule(
    UPDATE,
    Service,
    label="Teamlid wijzigen",
    requires=WIES_SOURCED,
    grants=[
        Grant(Role(ROLE_BUSINESS_MANAGER)),
    ],
)

rule(
    UPDATE,
    Placement,
    label="Plaatsing wijzigen",
    requires=WIES_SOURCED,
    grants=[
        Grant(Role(ROLE_BUSINESS_MANAGER)),
    ],
)

rule(
    UPDATE,
    Colleague,
    label="Collega wijzigen",
    grants=[
        Grant(Role(ROLE_USER_ADMIN)),
        Grant(Anyone(), SELF),
    ],
)

rule(
    UPDATE,
    User,
    label="Gebruiker wijzigen",
    grants=[
        Grant(Role(ROLE_USER_ADMIN)),
        Grant(Anyone(), SELF),
    ],
)


# --- Whole-object DELETE rules ----------------------------------------------

rule(
    DELETE,
    Assignment,
    label="Opdracht verwijderen",
    grants=[
        Grant(Role(ROLE_BUSINESS_MANAGER)),
    ],
)


# --- Field-level UPDATE rules -----------------------------------------------

# On an opdracht from OTYS only its own Business Manager and whoever is placed keep
# these up; the rest of it is kept in OTYS.

rule(
    UPDATE,
    AssignmentEditables.name,
    label="Naam van een opdracht wijzigen",
    grants=[
        Grant(Role(ROLE_BUSINESS_MANAGER), requires=WIES_SOURCED),
        Grant(Role(ROLE_BUSINESS_MANAGER), OWN),
        Grant(Anyone(), PLACED),
    ],
)

rule(
    UPDATE,
    AssignmentEditables.extra_info,
    label="Opdrachtomschrijving wijzigen",
    grants=[
        Grant(Role(ROLE_BUSINESS_MANAGER), requires=WIES_SOURCED),
        Grant(Role(ROLE_BUSINESS_MANAGER), OWN),
        Grant(Anyone(), PLACED),
    ],
)

rule(
    UPDATE,
    ServiceEditables.description,
    label="Taken wijzigen",
    grants=[
        Grant(Role(ROLE_BUSINESS_MANAGER), requires=WIES_SOURCED),
        Grant(Role(ROLE_BUSINESS_MANAGER), OWN),
        Grant(Anyone(), PLACED_ON_SERVICE),
    ],
)

rule(
    READ,
    ContractPeriod,
    label="Contracturen van een collega zien",
    grants=[
        Grant(Role(ROLE_BUSINESS_MANAGER)),
        Grant(Role(ROLE_USER_ADMIN)),
    ],
)

# A Business Manager plans with the hours and so reads them; keeping them is beheer.
rule(
    UPDATE,
    ContractPeriod,
    label="Contracturen van een collega bijhouden",
    grants=[Grant(Role(ROLE_USER_ADMIN))],
)

# Seeing the list and deciding are one right: nobody needs to read requests
# without being able to act on them.
rule(
    UPDATE,
    AccessRequest,
    label="Toegangsaanvragen beoordelen",
    grants=[Grant(Role(ROLE_USER_ADMIN))],
)


def may_decide_access_requests(user) -> bool:
    return has_permission(UPDATE, AccessRequest(), user)


# Nobody: an address is changed on the user form, which is where ``may_change_email``
# can see the new one and refuse a move to or from a STAFF_EMAILS address.
rule(
    UPDATE,
    UserEditables.email,
    label="E-mailadres wijzigen met het potlood",
    grants=[],
)
