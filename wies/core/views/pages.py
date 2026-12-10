"""Static pages, error pages and robots.txt."""

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static

from wies.core.services.access_requests import AccessRequestState, AccessState
from wies.core.services.dates import local_day
from wies.core.services.sitemap import sitemap_sections
from wies.core.services.users import (
    is_allowed_email_domain,
)

from .access_requests import ACCESS_REQUEST_SENT_SESSION_KEY, access_request_state

# Static path of the WCAG audit report that /toegankelijkheid/onderzoek/ serves.
# A new audit: drop the HTML next to this one, point this at it, and leave the
# old file in place -- the URL stays put, so the register's link keeps working.
CURRENT_AUDIT_REPORT = "toegankelijkheid/onderzoek-wcag22-2026-09-30.html"


@login_not_required  # page cannot require login because you land on this after unsuccesful login
def no_access(request):
    email = request.session.get("failed_login_email")
    access = access_request_state(request)
    just_sent = request.session.pop(ACCESS_REQUEST_SENT_SESSION_KEY, False)
    kind = access.kind if access else None
    return render(
        request,
        "no_access.html",
        {
            "email": email,
            "is_allowed_domain": email and is_allowed_email_domain(email),
            "allowed_domains": ", ".join(settings.ALLOWED_EMAIL_DOMAINS),
            "access": access,
            "banner": _access_banner(access, just_sent=just_sent) if access else None,
            "request_intro": _REQUEST_INTROS.get(kind, "") if access and access.may_request else "",
            "request_button_text": "Vraag opnieuw toegang aan" if kind == AccessState.REJECTED else "Vraag toegang aan",
            "logout_text": (
                "Log uit" if kind in (AccessState.PENDING, AccessState.REJECTED) else "Uitloggen en opnieuw proberen"
            ),
        },
    )


_REQUEST_INTROS = {
    AccessState.FORM: "Vraag hier toegang aan als je bij ODI werkt. Een gebruikersbeheerder beoordeelt je aanvraag.",
    AccessState.REJECTED: "Je kunt opnieuw toegang aanvragen.",
}


def _access_banner(access: AccessRequestState, *, just_sent: bool) -> dict | None:
    """The banner above the request button: what became of an earlier request."""
    access_request = access.access_request
    requested = f"Je hebt op {local_day(access_request.created_at)} toegang aangevraagd." if access_request else ""
    match access.kind:
        case AccessState.REJECTED:
            return {
                "variant": "warning",
                "text": "Je aanvraag is afgewezen",
                "supporting_text": f"{requested} Een gebruikersbeheerder heeft deze aanvraag afgewezen.",
                "reason": access_request.decision_note,
                "contact": True,
            }
        case AccessState.PENDING if just_sent:
            # "Meestal": the beheerder can untick the mail.
            how_you_hear = (
                "Je krijgt het besluit meestal per e-mail. "
                "Je kunt ook later opnieuw inloggen om te zien of je toegang hebt."
                if settings.EMAIL_ENABLED
                else "Log later opnieuw in om te zien of je toegang hebt."
            )
            return {
                "variant": "success",
                "text": "Je aanvraag is verstuurd",
                "supporting_text": f"Een gebruikersbeheerder beoordeelt je aanvraag. {how_you_hear}",
            }
        case AccessState.PENDING:
            return {
                "variant": "neutral",
                "icon": "clock",
                "text": "Je aanvraag wacht nog op beoordeling",
                "supporting_text": requested,
                "contact": True,
            }
        case AccessState.ACCOUNT_EXISTS:
            return {
                "variant": "warning",
                "text": "Er bestaat al een account met dit e-mailadres",
                "supporting_text": "Dat account hoort bij een andere inlog. Daarom kun je hier geen toegang aanvragen.",
                "contact": True,
            }
    return None


def contact(request):
    return render(request, "contact.html")


def faq(request):
    return render(request, "faq.html")


def handleiding(request):
    return render(request, "handleiding.html")


def privacy(request):
    return render(request, "privacy.html")


def beveiliging(request):
    return render(request, "security.html")


def toegankelijkheid(request):
    return render(request, "toegankelijkheid.html")


def sitemap(request):
    return render(request, "sitemap.html", {"sections": sitemap_sections(request)})


# Public because the DigiToegankelijk register links straight at this URL, and
# that URL must never move: it sits in a public register that regulators check.
# Hence the redirect — the report is a static file, so in production its own name
# carries a hash that changes with every new version.
@login_not_required
def toegankelijkheid_onderzoek(request):
    """The WCAG audit report the toegankelijkheidsverklaring points at."""
    return redirect(static(CURRENT_AUDIT_REPORT))


@login_not_required
def error_400(request, exception=None):
    return render(request, "400.html", status=400)


@login_not_required
def error_403(request, exception=None):
    return render(request, "403.html", status=403)


@login_not_required
def error_404(request, exception=None):
    return render(request, "404.html", status=404)


@login_not_required
def error_500(request):
    return render(request, "500.html", status=500)


@login_not_required
def robots_txt(request):
    """Serves robots.txt, blocking crawlers and AI scrapers."""
    content = """# Disallow all crawlers
User-agent: *
Disallow: /

# AI scrapers
User-agent: GPTBot
Disallow: /

User-agent: ChatGPT-User
Disallow: /

User-agent: CCBot
Disallow: /

User-agent: Google-Extended
Disallow: /

User-agent: anthropic-ai
Disallow: /

User-agent: Claude-Web
Disallow: /

User-agent: Bytespider
Disallow: /

User-agent: cohere-ai
Disallow: /

User-agent: PerplexityBot
Disallow: /

User-agent: Amazonbot
Disallow: /

User-agent: FacebookBot
Disallow: /

User-agent: Meta-ExternalAgent
Disallow: /

User-agent: Applebot-Extended
Disallow: /
"""
    return HttpResponse(content, content_type="text/plain")
