"""
URL configuration for wies project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.urls import include, path
from django.views.generic import RedirectView

from wies.core.views.access_requests import (
    access_request_approve,
    access_request_create,
    access_request_reject,
)
from wies.core.views.assignments import (
    AanvraagListView,
    assignment_create_sheet,
    assignment_delete,
    assignment_edit_view,
    assignment_import_csv,
    assignment_import_errors,
    assignment_member_delete_view,
    assignment_member_edit_view,
)
from wies.core.views.bezetting import bezetting
from wies.core.views.client_picker import client_modal
from wies.core.views.events import assignment_events_partial
from wies.core.views.inline_edit import inline_edit_view
from wies.core.views.labels import label_admin, label_category_delete, label_category_manage, label_delete, label_form
from wies.core.views.pages import (
    beveiliging,
    contact,
    error_400,
    error_403,
    error_404,
    error_500,
    faq,
    handleiding,
    no_access,
    privacy,
    robots_txt,
    sitemap,
    toegankelijkheid,
    toegankelijkheid_onderzoek,
)
from wies.core.views.placements import PlacementOverviewView, placement_edit_view
from wies.core.views.profile import (
    onboarding_assignment_edit,
    onboarding_complete,
    profile_labels_edit,
    profile_name_edit,
    user_profile,
    user_theme,
)
from wies.core.views.search import search_suggestions
from wies.core.views.skills import skill_admin, skill_create, skill_delete, skill_merge, skill_rename
from wies.core.views.staff import delete_error, error_detail, error_table, role_matrix, staff_dashboard, staff_database
from wies.core.views.suborganizations import (
    suborganization_admin,
    suborganization_create,
    suborganization_delete,
    suborganization_edit,
)
from wies.core.views.users import (
    UserListView,
    contract_period_add,
    contract_period_delete,
    contract_period_edit,
    user_create,
    user_delete,
    user_edit,
    user_import_csv,
)
from wies.rijksauth.views import auth, login, logout

urlpatterns = [
    # Well-known paths
    path("favicon.ico", RedirectView.as_view(url=settings.STATIC_URL + "favicon.ico", permanent=False)),
    path("robots.txt", robots_txt, name="robots-txt"),
    path(
        ".well-known/security.txt",
        # login_not_required so the LoginRequiredMiddleware does not bounce anonymous
        # scanners to SSO before the redirect to the NCSC central file can run.
        login_not_required(RedirectView.as_view(url="https://www.ncsc.nl/.well-known/security.txt", permanent=False)),
        name="security-txt",
    ),
    # Wies
    path("", PlacementOverviewView.as_view(), name="home"),
    path("inloggen/", login, name="login"),
    path("geen-toegang/", no_access, name="no-access"),
    path("geen-toegang/aanvragen/", access_request_create, name="access-request-create"),
    path("uitloggen/", logout, name="logout"),
    path("auth/", auth, name="auth"),
    path("aanvragen/", AanvraagListView.as_view(), name="assignment-list"),
    path("opdrachten/", RedirectView.as_view(pattern_name="assignment-list", query_string=True)),
    path("opdrachten/invoeren/", assignment_create_sheet, name="assignment-create-sheet"),
    path("opdrachten/importeren/", assignment_import_csv, name="assignment-import-csv"),
    path("opdrachten/importeren/fouten.csv", assignment_import_errors, name="assignment-import-errors"),
    path("opdrachten/<uuid:public_id>/events/", assignment_events_partial, name="assignment-events-partial"),
    path("opdrachten/<uuid:public_id>/verwijderen/", assignment_delete, name="assignment-delete"),
    path(
        "business-management/",
        RedirectView.as_view(pattern_name="bezetting", permanent=False),
        name="business-management",
    ),
    path("business-management/bezetting/", bezetting, name="bezetting"),
    path("beheer/", RedirectView.as_view(pattern_name="admin-users", permanent=False), name="admin"),
    path("beheer/gebruikers/", UserListView.as_view(), name="admin-users"),
    path("beheer/gebruikers/aanmaken/", user_create, name="user-create"),
    path("beheer/gebruikers/<uuid:public_id>/bewerken/", user_edit, name="user-edit"),
    path("beheer/gebruikers/<uuid:public_id>/verwijderen/", user_delete, name="user-delete"),
    path("beheer/gebruikers/importeren/", user_import_csv, name="user-import-csv"),
    path(
        "beheer/toegangsaanvragen/<uuid:public_id>/goedkeuren/",
        access_request_approve,
        name="access-request-approve",
    ),
    path("beheer/toegangsaanvragen/<uuid:public_id>/afwijzen/", access_request_reject, name="access-request-reject"),
    path("beheer/labels/", label_admin, name="label-admin"),
    path("beheer/labels/categorieen/", label_category_manage, name="label-category-manage"),
    path("beheer/labels/categorie/<uuid:public_id>/verwijderen/", label_category_delete, name="label-category-delete"),
    path("beheer/labels/toevoegen/", label_form, name="label-form-create"),
    path("beheer/labels/<uuid:public_id>/", label_form, name="label-form-edit"),
    path("beheer/labels/<uuid:public_id>/verwijderen/", label_delete, name="label-delete"),
    path("beheer/onderdelen/", suborganization_admin, name="suborganization-admin"),
    path("beheer/onderdelen/aanmaken/", suborganization_create, name="suborganization-create"),
    path("beheer/onderdelen/<uuid:public_id>/bewerken/", suborganization_edit, name="suborganization-edit"),
    path("beheer/onderdelen/<uuid:public_id>/verwijderen/", suborganization_delete, name="suborganization-delete"),
    path("beheer/rollen/", role_matrix, name="role-matrix"),
    path("beheer/opdrachtrollen/", skill_admin, name="skill-admin"),
    path("beheer/opdrachtrollen/toevoegen/", skill_create, name="skill-create"),
    path("beheer/opdrachtrollen/<uuid:public_id>/", skill_rename, name="skill-rename"),
    path("beheer/opdrachtrollen/<uuid:public_id>/samenvoegen/", skill_merge, name="skill-merge"),
    path("beheer/opdrachtrollen/<uuid:public_id>/verwijderen/", skill_delete, name="skill-delete"),
    path("beheer/statistieken/", staff_dashboard, name="staff-dashboard"),
    path("beheer/statistieken/foutmeldingen/", error_table, name="error-table"),
    path("beheer/statistieken/fout/<uuid:public_id>/", error_detail, name="error-detail"),
    path("beheer/statistieken/fout/<uuid:public_id>/verwijderen/", delete_error, name="delete-error"),
    path("beheer/database/", staff_database, name="staff-database"),
    path("profiel/", user_profile, name="user-profile"),
    path("profiel/naam/", profile_name_edit, name="profile-name-edit"),
    path("profiel/labels/", profile_labels_edit, name="profile-labels-edit"),
    path("contracturen/collega/<uuid:colleague_public_id>/", contract_period_add, name="contract-period-add"),
    path("contracturen/<uuid:public_id>/", contract_period_edit, name="contract-period-edit"),
    path("contracturen/<uuid:public_id>/verwijderen/", contract_period_delete, name="contract-period-delete"),
    path("profiel/weergave/", user_theme, name="user-theme"),
    path("onboarding/voltooien/", onboarding_complete, name="onboarding-complete"),
    path("onboarding/opdracht/<uuid:public_id>/", onboarding_assignment_edit, name="onboarding-assignment-edit"),
    path("contact/", contact, name="contact"),
    path("faq/", faq, name="faq"),
    path("handleiding/", handleiding, name="handleiding"),
    path("privacy/", privacy, name="privacy"),
    path("beveiliging/", beveiliging, name="beveiliging"),
    path("toegankelijkheid/", toegankelijkheid, name="toegankelijkheid"),
    path("toegankelijkheid/onderzoek/", toegankelijkheid_onderzoek, name="toegankelijkheid-onderzoek"),
    path("sitemap/", sitemap, name="sitemap"),
    path("zoek-suggesties/", search_suggestions, name="search-suggestions"),
    path("client-modal/", client_modal, name="client-modal"),
    path(
        "inline-edit/<slug:model_label>/<uuid:public_id>/<slug:name>/",
        inline_edit_view,
        name="inline-edit",
    ),
    path("plaatsing/<uuid:public_id>/bewerken/", placement_edit_view, name="placement-edit"),
    path("opdracht/<uuid:public_id>/bewerken/", assignment_edit_view, name="assignment-edit"),
    path("opdracht/<uuid:public_id>/teamlid/", assignment_member_edit_view, name="assignment-member-edit"),
    path(
        "opdracht/<uuid:public_id>/teamlid/<uuid:service_public_id>/verwijderen/",
        assignment_member_delete_view,
        name="assignment-member-delete",
    ),
    # ODI start page
    path("odi-startpagina/", include("wies.startpage.urls")),
]

# Custom error handlers
handler400 = error_400
handler403 = error_403
handler404 = error_404
handler500 = error_500

if settings.DEBUG:
    urlpatterns += [
        path("test-400/", error_400, name="test-400"),
        path("test-403/", error_403, name="test-403"),
        path("test-404/", error_404, name="test-404"),
        path("test-500/", error_500, name="test-500"),
    ]
