import json
from pathlib import Path

from django.conf import settings
from django.contrib.messages import get_messages
from django.contrib.staticfiles import finders
from django.core.serializers.json import DjangoJSONEncoder
from django.middleware.csrf import get_token
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from jinja2 import Environment

from wies.core.editables import (
    AssignmentEditables,
    ColleagueEditables,
    PlacementEditables,
    ServiceEditables,
    UserEditables,
)
from wies.core.form_mixins import DATE_FORMAT_HINT, KNOWN_SUFFIX, end_date_known, wire_field_errors
from wies.core.inline_edit.jinja import inline_edit, inline_edit_form
from wies.core.roles import role_label
from wies.core.services import access_requests
from wies.core.services.avatars import (
    avatar_colour,
    colour_css,
    onderdeel_tag_colour,
    request_suborganization_colours,
)
from wies.core.services.dates import NL_TIMEZONE, datum_nl
from wies.core.services.markdown import is_long_text, render_markdown
from wies.core.services.organizations import get_org_breadcrumb, get_org_levels_action
from wies.core.services.urls import current_page_path, url_with_param, url_without_param
from wies.core.services.version import get_app_version, get_nldd_version
from wies.core.visibility_rules import show_bm_page, show_staff_pages, show_user_admin_pages


def datetime_nl(dt, fmt="%Y-%m-%d %H:%M:%S"):
    """Format a timezone-aware datetime in Dutch local time (Europe/Amsterdam).

    The project stores times in UTC (TIME_ZONE=UTC); this converts to the local
    zone for display, honouring daylight saving.
    """
    if dt is None:
        return ""
    if timezone.is_aware(dt):
        dt = dt.astimezone(NL_TIMEZONE)
    return dt.strftime(fmt)


def pending_access_request_count(request) -> int:
    """The counter on Gebruikers in the admin sidebar, which only Gebruikersbeheerders see."""
    return access_requests.pending_count()


def json_attr(value) -> str:
    """JSON text for an HTML attribute: ``data-x="{{ value|json_attr }}"``.

    A plain str, so autoescaping escapes it like any other attribute value; the
    page reads it back with ``JSON.parse(el.dataset.x)``. Replaces Django's
    ``json_script``: htmx (allowScriptTags off) strips every <script> from
    swapped content, data blocks included.
    """
    return json.dumps(value, cls=DjangoJSONEncoder)


def tijdgeleden(dt):
    """Returns Dutch relative time string, e.g. '2 weken geleden'"""
    if dt is None:
        return ""

    SECONDS_PER_MINUTE = 60  # noqa: N806
    MINUTES_PER_HOUR = 60  # noqa: N806
    HOURS_PER_DAY = 24  # noqa: N806
    DAYS_PER_WEEK = 7  # noqa: N806
    MAX_WEEKS = 5  # noqa: N806
    MONTHS_PER_YEAR = 12  # noqa: N806
    DAYS_PER_MONTH = 30  # noqa: N806
    DAYS_PER_YEAR = 365  # noqa: N806

    delta = timezone.now() - dt
    seconds = int(delta.total_seconds())
    if seconds < SECONDS_PER_MINUTE:
        return "zojuist"
    minutes = seconds // SECONDS_PER_MINUTE
    if minutes < MINUTES_PER_HOUR:
        return f"{minutes} {'minuut' if minutes == 1 else 'minuten'} geleden"
    hours = minutes // MINUTES_PER_HOUR
    if hours < HOURS_PER_DAY:
        return f"{hours} uur geleden"
    days = delta.days
    if days < DAYS_PER_WEEK:
        return f"{days} {'dag' if days == 1 else 'dagen'} geleden"
    weeks = days // DAYS_PER_WEEK
    if weeks < MAX_WEEKS:
        return f"{weeks} {'week' if weeks == 1 else 'weken'} geleden"
    months = days // DAYS_PER_MONTH
    if months < MONTHS_PER_YEAR:
        return f"{months} {'maand' if months == 1 else 'maanden'} geleden"
    years = days // DAYS_PER_YEAR
    return f"{years} jaar geleden"


def bankduur(days):
    """How long someone has been free, in Dutch, from a number of whole days.

    A duration, not a moment: "3 jaar" rather than tijdgeleden's "3 jaar
    geleden", because it reads as a state someone is in ("vrij: 3 jaar"), and it
    takes days rather than a datetime since the source is a date difference.

    Rounded to the largest unit that still says something useful. Nobody plans
    around "1205 dagen".
    """
    if days is None:
        return ""

    DAYS_PER_WEEK = 7  # noqa: N806
    MAX_WEEKS = 5  # noqa: N806
    DAYS_PER_MONTH = 30  # noqa: N806
    MONTHS_PER_YEAR = 12  # noqa: N806
    DAYS_PER_YEAR = 365  # noqa: N806

    if days < 1:
        return "vandaag vrij"
    if days < DAYS_PER_WEEK:
        return f"{days} {'dag' if days == 1 else 'dagen'} vrij"
    weeks = days // DAYS_PER_WEEK
    if weeks < MAX_WEEKS:
        return f"{weeks} {'week' if weeks == 1 else 'weken'} vrij"
    months = days // DAYS_PER_MONTH
    if months < MONTHS_PER_YEAR:
        return f"{months} {'maand' if months == 1 else 'maanden'} vrij"
    years = days // DAYS_PER_YEAR
    return f"{years} jaar vrij" if years > 1 else "1 jaar vrij"


def get_csrf_hidden_input(request):
    """Returns a hidden input field with CSRF token"""
    token = get_token(request)
    return format_html('<input type="hidden" name="csrfmiddlewaretoken" value="{}">', token)


def nldd_asset(filename: str) -> str:
    """URL for a vendored design-system asset, cache-busted on its version.

    The file names are fixed (nldd.min.js, css/global.css), so without this a
    browser can keep serving the previous design system from cache after an
    upgrade. See get_nldd_version for why production does not need it.
    """
    url = static(f"vendor/nldd/{filename}")
    version = get_nldd_version()
    return f"{url}?v={version}" if version else url


def app_asset(filename: str) -> str:
    """URL for one of our own static files, cache-busted on its mtime.

    Same reason as nldd_asset, for the files we write ourselves: runserver
    serves static straight from disk without Cache-Control, so a browser falls
    back to heuristic caching and can keep running a stale ui_handlers.js or
    app.css after an edit — the file name never changes. APP_VERSION is no use
    as the token here: it is <branch>-<short-sha> in development and does not
    move when you save a file.

    DEBUG only. Production runs WhiteNoise's manifest storage, which content-
    hashes the names, so the query would add nothing and the stat() per asset
    per request would cost something. Also skipped when the file cannot be
    found, so a typo'd path still renders (and still 404s, visibly).
    """
    url = static(filename)
    if not settings.DEBUG:
        return url
    path = finders.find(filename)
    if not path:
        return url
    return f"{url}?v={int(Path(path).stat().st_mtime)}"


def environment(**options):
    env = Environment(**options)  # noqa: S701 - autoescape handled by Django
    env.globals.update(
        {
            "static": static,
            "nldd_asset": nldd_asset,
            "app_asset": app_asset,
            "url": reverse,
            "get_csrf_token": get_token,
            "get_csrf_hidden_input": get_csrf_hidden_input,
            "get_messages": get_messages,
            "show_bm_page": show_bm_page,
            "show_staff_pages": show_staff_pages,
            "show_user_admin_pages": show_user_admin_pages,
            "pending_access_request_count": pending_access_request_count,
            "role_label": role_label,
            "avatar_colour": avatar_colour,
            "onderdeel_tag_colour": onderdeel_tag_colour,
            "onderdeel_colour_css": colour_css,
            "request_suborganization_colours": request_suborganization_colours,
            "DEBUG": settings.DEBUG,
            "APP_VERSION": get_app_version(),
            "inline_edit": inline_edit,
            "inline_edit_form": inline_edit_form,
            "wire_field_errors": wire_field_errors,
            "is_long_text": is_long_text,
            "date_format_hint": DATE_FORMAT_HINT,
            "end_date_known": end_date_known,
            "known_suffix": KNOWN_SUFFIX,
            "get_org_breadcrumb": get_org_breadcrumb,
            "get_org_levels_action": get_org_levels_action,
            "current_page_path": current_page_path,
            "url_with_param": url_with_param,
            "url_without_param": url_without_param,
            "AssignmentEditables": AssignmentEditables,
            "ColleagueEditables": ColleagueEditables,
            "PlacementEditables": PlacementEditables,
            "ServiceEditables": ServiceEditables,
            "UserEditables": UserEditables,
        }
    )
    env.filters["datum_nl"] = datum_nl
    env.filters["markdown"] = render_markdown
    env.filters["bankduur"] = bankduur
    env.filters["datetime_nl"] = datetime_nl
    env.filters["tijdgeleden"] = tijdgeleden
    env.filters["json_attr"] = json_attr
    # No `|safe`: it switches off autoescaping for a whole string and is a big security footgun
    del env.filters["safe"]

    return env
