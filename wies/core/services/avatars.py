"""The colour of a colleague's avatar: one per onderdeel."""

from django.utils.html import format_html
from jinja2 import pass_context

from wies.core.models import Suborganization

# NLDD category colours whose filled pair (background, initials) reaches 4.5:1
# in light and dark mode alike.
AVATAR_COLOURS = (
    "lintblauw",
    "paars",
    "robijnrood",
    "donkergroen",
    "oranje",
    "hemelblauw",
    "violet",
    "donkerbruin",
    "mosgroen",
    "roze",
    "donkerblauw",
    "donkergeel",
)


def suborganization_colours() -> dict[int, str]:
    """A colour per onderdeel id, handed out in creation order.

    Creation order rather than name: a new onderdeel takes the next colour and
    leaves every existing one as it was. Past twelve the colours repeat.
    """
    ids = Suborganization.objects.order_by("id").values_list("id", flat=True)
    return {sub_id: AVATAR_COLOURS[i % len(AVATAR_COLOURS)] for i, sub_id in enumerate(ids)}


@pass_context
def avatar_colour(context, suborganization_id: int | None) -> str:
    """Attributes for an nldd-avatar that fill it in its onderdeel's colour.

    nldd-avatar has no colour attribute: `color="content"` fills it with the
    context content colour and draws the initials in the contrast colour, so
    both are set to the category's filled pair. Nothing without an onderdeel.
    """
    if suborganization_id is None:
        return ""
    request = context.get("request")
    # Once per request, not once per avatar: a list renders dozens.
    colours = getattr(request, "avatar_colours", None)
    if colours is None:
        colours = suborganization_colours()
        if request is not None:
            request.avatar_colours = colours
    colour = colours.get(suborganization_id)
    if colour is None:
        return ""
    return format_html(
        ' color="content" style="--context-content-color: var(--semantics-categories-{0}-filled-background-color);'
        ' --semantics-content-contrast-color: var(--semantics-categories-{0}-filled-content-color)"',
        colour,
    )
