"""The colour of a colleague's avatar: one per onderdeel."""

from typing import TYPE_CHECKING

from django.utils.html import format_html
from jinja2 import pass_context

from wies.core.models import Suborganization

if TYPE_CHECKING:
    from django.http import HttpRequest

# Our own tints: the reference colour mixed half with white. Lichthemelblauw and
# lichtviolet are missing, as they look the same as lichtblauw and
# lichtrobijnrood.
LIGHT_TINTS = {
    "lichtoranje": "oranje",
    "lichtpaars": "paars",
    "lichtgroen": "groen",
    "lichtrobijnrood": "robijnrood",
    "lichtlintblauw": "lintblauw",
    "lichtrood": "rood",
    "lichtdonkergroen": "donkergroen",
    "lichtdonkerblauw": "donkerblauw",
}

# Initials in black on these light colours, in white on the rest: either way
# at least 4.5:1 against the colour.
DARK_INITIALS = frozenset({"donkergeel", "geel", "lichtblauw", "mintgroen", "oranje", "roze", *LIGHT_TINTS})


# nldd-avatar's own background without a colour, for the dots and the swatch
# that stand for "no colour".
NO_COLOUR_CSS = "light-dark(var(--primitives-color-neutral-100), var(--primitives-color-neutral-300))"


def colour_css(colour: str | None) -> str:
    """The CSS colour of an onderdeel colour name; grey for no colour."""
    if not colour:
        return NO_COLOUR_CSS
    if colour in LIGHT_TINTS:
        return f"color-mix(in srgb, var(--primitives-color-reference-{LIGHT_TINTS[colour]}) 50%, white)"
    return f"var(--primitives-color-reference-{colour})"


def suborganization_colours() -> dict[int, str]:
    """The chosen colour per onderdeel id; an onderdeel without one is left out."""
    return dict(Suborganization.objects.exclude(colour="").values_list("id", "colour"))


def request_suborganization_colours(request: HttpRequest | None) -> dict[int, str]:
    """`suborganization_colours`, computed once per request: a list renders dozens."""
    colours = getattr(request, "avatar_colours", None)
    if colours is None:
        colours = suborganization_colours()
        if request is not None:
            request.avatar_colours = colours
    return colours


@pass_context
def onderdeel_tag_colour(context, suborganization_id: int | None) -> str:
    """The nldd-tag `color` for an onderdeel: its avatar colour, else neutral.

    A tint has no tag colour of its own, so its tag takes the base colour.
    """
    if suborganization_id is None:
        return "neutral"
    colour = request_suborganization_colours(context.get("request")).get(suborganization_id, "neutral")
    return LIGHT_TINTS.get(colour, colour)


@pass_context
def avatar_colour(context, suborganization_id: int | None) -> str:
    """Attributes for an nldd-avatar that fill it in its onderdeel's colour.

    nldd-avatar has no colour attribute: `color="content"` fills it with the
    context content colour and draws the initials in the contrast colour, so
    both are set: the colour and black or white on top of it. Nothing for an
    onderdeel without a colour: the avatar keeps its own neutral colour.
    """
    if suborganization_id is None:
        return ""
    colours = request_suborganization_colours(context.get("request"))
    colour = colours.get(suborganization_id)
    if colour is None:
        return ""
    return format_html(
        ' color="content" style="--context-content-color: {0}; --semantics-content-contrast-color: {1}"',
        colour_css(colour),
        "black" if colour in DARK_INITIALS else "white",
    )
