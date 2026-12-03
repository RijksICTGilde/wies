"""Access requests: the sheet on the no-access page and the decisions on the user list."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required, permission_required
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from wies.core.forms import AccessRequestForm, AccessRequestRejectForm, UserCreateForm
from wies.core.models import AccessRequest, ContractPeriod
from wies.core.permission_engine import Verb, has_permission
from wies.core.permissions import may_decide_access_requests
from wies.core.roles import role_required
from wies.core.services import access_requests
from wies.core.services.users import is_allowed_email_domain, send_welcome_mail
from wies.rijksauth.views import FAILED_LOGIN_CLAIMS_SESSION_KEY

from ._common import hx_redirect
from .users import MAIL_FAILED, create_user_with_contract_period

# Set for one page view after a request was stored, so the page says it was sent.
ACCESS_REQUEST_SENT_SESSION_KEY = "access_request_sent"


def access_request_state(request) -> access_requests.AccessRequestState | None:
    """What the no-access page offers this login, or None when it offers no request.

    Read, not popped: the request sheet posts back to the same session. Logging out
    flushes it.
    """
    if request.user.is_authenticated:
        return None
    claims = request.session.get(FAILED_LOGIN_CLAIMS_SESSION_KEY)
    if not claims or not is_allowed_email_domain(claims["email"]):
        return None
    return access_requests.state_for_claims(claims)


def _back_to_no_access(request) -> HttpResponse:
    if "HX-Request" in request.headers:
        return hx_redirect(settings.AUTH_NO_ACCESS_URL)
    return redirect(settings.AUTH_NO_ACCESS_URL)


@login_not_required  # for a login that found no account; the session claims are the gate
def access_request_create(request):
    """The request sheet: GET returns it, POST stores the request.

    Only for a verified login without an account and without a pending request;
    anything else goes back to the page that explains why.
    """
    access = access_request_state(request)
    if access is None or not access.may_request:
        return _back_to_no_access(request)
    claims = request.session[FAILED_LOGIN_CLAIMS_SESSION_KEY]

    if request.method == "POST":
        form = AccessRequestForm(request.POST)
        if form.is_valid():
            if access_requests.submit_access_request(claims, form.cleaned_data, request=request):
                request.session[ACCESS_REQUEST_SENT_SESSION_KEY] = True
            return _back_to_no_access(request)
    else:
        form = AccessRequestForm(initial={"first_name": claims["given_name"], "last_name": claims["family_name"]})
    return render(
        request,
        "parts/access_request_sheet.html",
        {"content": form, "email": claims["email"], "form_post_url": reverse("access-request-create")},
    )


decide_access_requests_required = role_required(may_decide_access_requests)


def _back_to_user_list() -> HttpResponse:
    return hx_redirect(reverse("admin-users"))


def _pending_access_request_or_back(request, public_id):
    """``(request, None)`` while pending; ``(None, response)`` once decided.

    Two beheerders get the same notification: the second one's click must say what
    happened, and htmx shows nothing for a 404.
    """
    access_request = get_object_or_404(AccessRequest, public_id=public_id)
    if access_request.status == AccessRequest.Status.PENDING:
        return access_request, None
    return None, _already_decided(request, access_request)


def _already_decided(request, access_request) -> HttpResponse:
    messages.info(request, f"De toegangsaanvraag van {access_request.full_name} is al afgehandeld.")
    return _back_to_user_list()


@decide_access_requests_required
@permission_required("rijksauth.add_user", raise_exception=True)
def access_request_approve(request, public_id):
    """Approving is creating the user: the user sheet, prefilled, with the address
    locked to the one the request came from. ``create_user`` closes the request."""
    access_request, decided = _pending_access_request_or_back(request, public_id)
    if decided:
        return decided
    # Same gate as user_create: the sheet carries the first contract period.
    if not has_permission(Verb.UPDATE, ContractPeriod(), request.user):
        return HttpResponseForbidden()
    initial = {
        "first_name": access_request.first_name,
        "last_name": access_request.last_name,
        "email": access_request.email,
        "suborganization": access_request.suborganization,
    }
    form = UserCreateForm(request.POST if request.method == "POST" else None, initial=initial, editor=request.user)
    form.offer_mail(f"Stuur {access_request.first_name} een e-mail dat er toegang is")
    # Disabled: Django takes the initial value and ignores whatever is posted.
    form.fields["email"].disabled = True
    if request.method == "GET":
        form.fields["first_name"].widget.attrs["autofocus"] = True
    if request.method == "POST" and form.is_valid() and (user := create_user_with_contract_period(request, form)):
        text = (
            f"Gebruiker {user.first_name} {user.last_name} is toegevoegd. "
            f"De toegangsaanvraag van {user.first_name} is daarmee goedgekeurd."
        )
        if not form.cleaned_data["send_mail"]:
            messages.success(request, text)
        elif send_welcome_mail(user, request):
            messages.success(request, f"{text} {user.first_name} krijgt hierover een e-mail.")
        else:
            messages.warning(request, f"{text} {MAIL_FAILED.format(first_name=user.first_name)}")
        return _back_to_user_list()
    return render(
        request,
        "parts/user_form_modal.html",
        {
            "content": form,
            "form_post_url": reverse("access-request-approve", args=[access_request.public_id]),
            "modal_title": "Nieuwe gebruiker",
            "motivation": access_request.motivation,
            "form_button_label": "Voeg gebruiker toe",
            "modal_element_id": "userFormModal",
            "target_element_id": "userFormModal",
        },
    )


@decide_access_requests_required
def access_request_reject(request, public_id):
    access_request, decided = _pending_access_request_or_back(request, public_id)
    if decided:
        return decided
    form = AccessRequestRejectForm(request.POST if request.method == "POST" else None)
    form.offer_mail(f"Stuur {access_request.first_name} een e-mail met de afwijzing")
    if request.method == "POST" and form.is_valid():
        note = form.cleaned_data["decision_note"]
        if not access_requests.reject(access_request, request.user, note, request=request):
            return _already_decided(request, access_request)
        text = f"De toegangsaanvraag van {access_request.full_name} is afgewezen."
        first_name = access_request.first_name
        if not form.cleaned_data["send_mail"]:
            messages.success(request, text)
        elif access_requests.send_rejection_mail(access_request, request):
            messages.success(request, f"{text} {first_name} krijgt hierover een e-mail.")
        else:
            messages.warning(request, f"{text} {MAIL_FAILED.format(first_name=first_name)}")
        return _back_to_user_list()
    return render(
        request,
        "parts/access_request_reject_modal.html",
        {
            "content": form,
            "access_request": access_request,
            "form_post_url": reverse("access-request-reject", args=[access_request.public_id]),
        },
    )
