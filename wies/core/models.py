import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

SERVICE_STATUS = {
    "CONCEPT": "Concept",
    "OPEN": "Open",
    "GESLOTEN": "Gesloten",
}

SOURCE_CHOICES = {
    "otys_iir": "OTYS",
    "wies": "Wies",
}

# Upper bound for hours per week, on a contract and on a role alike.
MAX_HOURS_PER_WEEK = 40
# What a new role starts at: the common full-time contract, one click away from anything else.
DEFAULT_HOURS_PER_WEEK = 36
# A select rather than a number input: nldd-text-field has no number type.
HOURS_PER_WEEK_CHOICES = [("", " "), *((h, f"{h} uur") for h in range(1, MAX_HOURS_PER_WEEK + 1))]
REQUEST_DURATION_CHOICES = [
    (3, "3 maanden"),
    (6, "6 maanden"),
    (9, "9 maanden"),
    (12, "1 jaar"),
    (18, "18 maanden"),
    (24, "2 jaar"),
]


# The colours a user admin can give an onderdeel: the Rijkshuisstijl colours, as
# NLDD draws its theme swatches, the same in light and dark mode, without the
# muddy bruin, donkerbruin and mosgroen. After them come light tints of the
# darker ones (see services/avatars.py), for when there are more onderdelen.
SUBORGANIZATION_COLOURS = (
    "hemelblauw",
    "oranje",
    "robijnrood",
    "groen",
    "paars",
    "donkergeel",
    "lintblauw",
    "roze",
    "donkergroen",
    "lichtblauw",
    "violet",
    "rood",
    "mintgroen",
    "donkerblauw",
    "geel",
    "lichtoranje",
    "lichtpaars",
    "lichtgroen",
    "lichtrobijnrood",
    "lichtlintblauw",
    "lichtrood",
    "lichtdonkergroen",
    "lichtdonkerblauw",
)

# Name and colour; an onderdeel without a colour stays neutral.
DEFAULT_SUBORGANIZATIONS = {
    "I-Interim Rijk": "hemelblauw",
    "Rijksconsultants": "oranje",
    "Rijks ICT Gilde": "robijnrood",
    "Rijks I-Traineeship": "groen",
    "Innoveren met Impact": "",
    "RADIO": "",
    "Leer en ontwikkel campus": "",
    "Intercoach": "",
    "Mindful Rijk": "",
    "Gateway review": "",
    "Delta review": "",
    "Digi Gilde": "",
}


# The label category that tells the gilde a colleague belongs to ("ICT", "AI").
# Bezetting and the user list pick it out by this name, and everywhere else it is
# left out (label_categories_for_everyone); the base dummy data seeds it. A beheerder
# can rename the category in the label admin, and then this goes quiet, so the
# name lives here once and the dummy-data test guards it.
SUBGROEP_CATEGORY = "Subgroep"

DEFAULT_LABELS = {
    "Expertise": {
        "color": "#B3D7EE",
        "labels": {
            "Strategie, beleid, governance en compliance",
            "Architectuur en technologie",
            "Agile, project- programma- en portfoliomanagement",
            "Proces- en ketenmanagement",
            "Verander- en transformatiemanagement",
            "Interimmanagement en advies",
            "AI",
            "ICT",
            "Software en data engineering",
            "Cloud en platform technologie",
            "Security en privacy",
            "Opleiding, training en ontwikkeling",
            "Kennis- en innovatiemanagement",
        },
    },
}


class LabelCategory(models.Model):
    # URL-facing identifier; the integer PK is never exposed in URLs.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=100, unique=True)
    color = models.CharField(max_length=7)  # Hex color like #FF5733

    # Maps each stored hex (the choices offered in LabelCategoryForm) to an
    # NLDD `color` variant, which carries theme-aware category colours. The old
    # `--nldd-token-bg: <hex>` approach painted a light-only strip that showed
    # through the token in dark mode.
    _NLDD_COLOR_BY_HEX = {
        "#DCE3EA": "neutral",
        "#B3D7EE": "lichtblauw",
        "#FFE9B8": "geel",
        "#C4DBB7": "groen",
        "#F9DFDD": "rood",
    }

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def nldd_color(self) -> str:
        """NLDD `color` variant for this category."""
        return self._NLDD_COLOR_BY_HEX.get(self.color, "neutral")


class Label(models.Model):
    # URL-facing identifier; the integer PK is never exposed in URLs.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=100)
    category = models.ForeignKey("LabelCategory", models.CASCADE, related_name="labels")

    class Meta:
        ordering = [Lower("name")]
        unique_together = [["name", "category"]]

    def __str__(self):
        return f"{self.name}"


class Suborganization(models.Model):
    """A suborganisation ("onderdeel") a colleague belongs to. Exactly one per colleague."""

    # URL-facing identifier; the integer PK is never exposed in URLs.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=100, unique=True)
    colour = models.CharField(
        "Kleur",
        max_length=20,
        blank=True,
        choices=[(colour, colour.capitalize()) for colour in SUBORGANIZATION_COLOURS],
    )

    class Meta:
        ordering = [Lower("name")]

    def __str__(self):
        return self.name


class Skill(models.Model):
    # URL-facing identifier; the integer PK is never exposed in URLs (used as a filter value).
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=30, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Colleague(models.Model):
    # URL-facing identifier; the integer PK is never exposed in URLs.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="colleague"
    )
    name = models.CharField(max_length=200)
    email = models.EmailField()
    skills = models.ManyToManyField("Skill", blank=True)
    labels = models.ManyToManyField("Label", related_name="colleagues", blank=True)
    suborganization = models.ForeignKey(
        "Suborganization", on_delete=models.SET_NULL, null=True, blank=True, related_name="colleagues"
    )
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES)
    source_id = models.CharField(blank=True)
    source_url = models.URLField(blank=True)
    # placements via reversed relation

    # Display preference for the NLDD components: rendered server-side as
    # data-scheme on <html>, so the choice applies before first paint and
    # travels with the account instead of the browser.
    class Theme(models.TextChoices):
        SYSTEM = "system", "Systeem"
        LIGHT = "light", "Licht"
        DARK = "dark", "Donker"

    theme = models.CharField(max_length=6, choices=Theme.choices, default=Theme.SYSTEM)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), "source", name="unique_colleague_email_source_ci"),
        ]

    def __str__(self):
        return self.name


# Create your models here.
class ContractPeriod(models.Model):
    """Hours per week a colleague works under contract, kept as a history.

    A change (32 to 36) closes one period and opens the next, so the hours on
    any past date stay known. An empty end date means the period runs today.
    """

    # URL-facing identifier; the integer PK is never exposed in URLs.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    colleague = models.ForeignKey("Colleague", models.CASCADE, related_name="contract_periods")
    hours_per_week = models.PositiveSmallIntegerField(
        "Uren per week", validators=[MinValueValidator(1), MaxValueValidator(MAX_HOURS_PER_WEEK)]
    )
    start_date = models.DateField("Startdatum")
    end_date = models.DateField("Einddatum", null=True, blank=True)

    class Meta:
        ordering = ["-start_date"]
        verbose_name = "Contractperiode"
        verbose_name_plural = "Contractperioden"

    def __str__(self):
        until = self.end_date.isoformat() if self.end_date else "heden"
        return f"{self.colleague.name}: {self.hours_per_week} uur ({self.start_date.isoformat()} - {until})"

    def clean(self):
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "Einddatum moet op of na de startdatum liggen."})
        if self.colleague_id is None or self.start_date is None:
            return
        # Two periods on one colleague may not overlap, or the hours on a day
        # would be ambiguous. An open end runs forever.
        others = ContractPeriod.objects.filter(colleague_id=self.colleague_id).exclude(pk=self.pk)
        if self.end_date:
            others = others.filter(start_date__lte=self.end_date)
        overlapping = others.filter(Q(end_date__isnull=True) | Q(end_date__gte=self.start_date))
        if overlapping.exists():
            raise ValidationError({"start_date": "Deze periode overlapt met een andere contractperiode."})


class Assignment(models.Model):
    # URL-facing identifier; the integer PK is never exposed in URLs.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=200)
    start_date = models.DateField(blank=True, null=True)
    end_date = models.DateField(null=True, blank=True)
    # placements through foreignkey on Placement
    # services through foreignkey on Service
    organizations = models.ManyToManyField(
        "OrganizationUnit",
        through="AssignmentOrganizationUnit",
        related_name="assignments",
        verbose_name="Organisatie-eenheden",
    )
    owner = models.ForeignKey("Colleague", models.SET_NULL, null=True, blank=False, related_name="owned_assignments")
    extra_info = models.TextField(blank=True, max_length=5000)
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES)
    source_id = models.CharField(blank=True)
    source_url = models.URLField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True)

    def __str__(self):
        return self.name

    @property
    def phase(self):
        today_date = timezone.now().date()
        if None in (self.start_date, self.end_date):
            # this is undertermined
            return None
        if self.start_date > today_date:
            return "planned"
        if self.end_date < today_date:
            return "completed"
        return "active"


class Placement(models.Model):
    SERVICE = "SERVICE"
    PLACEMENT = "PLACEMENT"
    PERIOD_SOURCE_CHOICES = {SERVICE: "Zelfde als opdracht", PLACEMENT: "Afwijkend van opdracht"}

    # URL-facing identifier; the integer PK is never exposed in URLs.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    colleague = models.ForeignKey(
        "Colleague", models.CASCADE, related_name="placements"
    )  # if we implement anonymization, this should maybe be changed
    service = models.ForeignKey("Service", models.CASCADE, related_name="placements")
    period_source = models.CharField(max_length=10, choices=PERIOD_SOURCE_CHOICES, default=SERVICE)
    specific_start_date = models.DateField(null=True, blank=True)  # do not use, use properties below
    specific_end_date = models.DateField(null=True, blank=True)  # do not use, use properties below
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES)
    source_id = models.CharField(blank=True)
    source_url = models.URLField(blank=True)  # only for non wies

    def __str__(self):
        return f"{self.colleague.name} - {self.service.description}"

    @property
    def start_date(self):
        """
        This property has N+1 query issues.
        Use `core.querysets.annotate_placement_dates` instead for batch operations.
        """
        if self.period_source == "SERVICE":
            return self.service.start_date
        return self.specific_start_date

    @property
    def end_date(self):
        """
        This property has N+1 query issues.
        Use `core.querysets.annotate_placement_dates` instead for batch operations.
        """
        if self.period_source == "SERVICE":
            return self.service.end_date
        return self.specific_end_date


class Service(models.Model):
    ASSIGNMENT = "ASSIGNMENT"
    SERVICE = "SERVICE"
    PERIOD_SOURCE_CHOICES = {ASSIGNMENT: "Zelfde als opdracht", SERVICE: "Afwijkend van opdracht"}

    # URL-facing identifier; the integer PK is never exposed in URLs.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    assignment = models.ForeignKey("Assignment", models.CASCADE, related_name="services")
    description = models.CharField(max_length=500, blank=True)
    # The vacancy text of an aanvraag, apart from ``description`` (the role's
    # "Taken"), so a long posting does not become the placed colleague's cv text.
    request_description = models.TextField("Aanvraagomschrijving", blank=True, max_length=10000)
    location = models.CharField("Standplaats", max_length=100, blank=True)
    # An aanvraag often knows when and how long, not which dates: "per direct,
    # for a year". Only an aanvraag carries these; filling it asks for dates.
    starts_immediately = models.BooleanField("Per direct", default=False)
    duration_months = models.PositiveSmallIntegerField("Duur", null=True, blank=True, choices=REQUEST_DURATION_CHOICES)
    skill = models.ForeignKey("Skill", models.SET_NULL, related_name="services", null=True, blank=True)
    period_source = models.CharField(max_length=10, choices=PERIOD_SOURCE_CHOICES, default=ASSIGNMENT)
    specific_start_date = models.DateField(null=True, blank=True)  # do not use directly, see property below
    specific_end_date = models.DateField(null=True, blank=True)  # do not use directly, see property below
    # On the role rather than the placement, so an open aanvraag carries hours
    # too; a placement counts the hours of its role.
    hours_per_week = models.PositiveSmallIntegerField(
        "Uren per week",
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_HOURS_PER_WEEK)],
    )
    # placements via reverse relation
    status = models.CharField(max_length=20, choices=SERVICE_STATUS, default="OPEN")
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES)
    source_id = models.CharField(blank=True)
    source_url = models.URLField(blank=True)  # only for non wies

    def __str__(self):
        return f"{self.description}"

    @property
    def start_date(self):
        """
        This does not scale well on batch operations
        consider a dedicated function similar to `core.querysets.annotate_placement_dates`
        """
        if self.period_source == "ASSIGNMENT":
            return self.assignment.start_date
        return self.specific_start_date

    @property
    def end_date(self):
        """
        This does not scale well on batch operations
        consider a dedicated function similar to `core.querysets.annotate_placement_dates`
        """
        if self.period_source == "ASSIGNMENT":
            return self.assignment.end_date
        return self.specific_end_date


class AccessRequest(models.Model):
    """Someone without an account asking for access from the no-access page.

    The address comes from the verified OIDC login, never from the form.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Wacht op beoordeling"
        APPROVED = "approved", "Goedgekeurd"
        REJECTED = "rejected", "Afgewezen"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    email = models.EmailField(verbose_name="E-mailadres")
    first_name = models.CharField(max_length=150, verbose_name="Voornaam")
    last_name = models.CharField(max_length=150, verbose_name="Achternaam")
    suborganization = models.ForeignKey(
        Suborganization,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="access_requests",
        verbose_name="Onderdeel",
    )
    motivation = models.TextField(blank=True, max_length=500, verbose_name="Toelichting")
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="decided_access_requests",
    )
    decision_note = models.TextField(blank=True, max_length=500, verbose_name="Reden")
    created_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="access_requests",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # Also the guard against a double submit: the second insert fails.
            models.UniqueConstraint(
                Lower("email"),
                condition=Q(status="pending"),
                name="unique_pending_access_request_per_email",
            ),
        ]

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.email})"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"


class EventAction(models.TextChoices):
    CREATE = "create", "Aangemaakt"
    UPDATE = "update", "Gewijzigd"
    DELETE = "delete", "Verwijderd"
    DEACTIVATE = "deactivate", "Gedeactiveerd"


class EventSource(models.TextChoices):
    USER = "user", "Gebruiker"
    SYNC = "sync", "Sync"
    # No actor: the deploy did it. Today only ensure_initial_user, which grants
    # roles from an environment variable and so has nobody to attribute them to.
    SYSTEM = "system", "Systeem"


class Event(models.Model):
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)
    # user FK for live display (current name, future avatar). SET_NULL preserves event on user deletion.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    # frozen audit fields — never shown in UI (GDPR), only for security/admin access
    user_email = models.EmailField(max_length=255, blank=True, db_index=True)
    object_type = models.CharField(max_length=64, db_index=True)
    action = models.CharField(max_length=16, choices=EventAction)
    source = models.CharField(max_length=16, choices=EventSource)
    object_id = models.IntegerField(null=True, blank=True)
    # device approximation for BIO: request metadata (best-effort, null/empty for system/sync events).
    # ip = derived client IP (trusted hop, spoofable); forwarded_for = raw X-Forwarded-For (evidence);
    # remote_addr = TCP peer, the only non-spoofable element; user_agent = raw header.
    ip = models.GenericIPAddressField(null=True, blank=True)
    forwarded_for = models.CharField(max_length=512, blank=True, default="")
    remote_addr = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True, default="")
    context = models.JSONField(default=dict, encoder=DjangoJSONEncoder)

    class Meta:
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def __str__(self):
        return f"{self.object_type}.{self.action} ({self.user_email})"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            original_timestamp = Event.objects.only("timestamp").get(pk=self.pk).timestamp
            if original_timestamp != self.timestamp:
                msg = "Event.timestamp is immutable"
                raise ValueError(msg)
        super().save(*args, **kwargs)


class ErrorEvent(models.Model):
    """A captured production error (unhandled 500 or background task failure).

    Written by the logging handler in `wies.core.monitoring`; runtime-generated,
    so no seed/dummy data. Inspected by staff on the statistieken page.
    """

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)
    level = models.CharField(max_length=16, blank=True)
    logger_name = models.CharField(max_length=255, blank=True)
    message = models.TextField(blank=True)
    # The raised exception's class name (e.g. "TypeError") and its str(), pulled
    # from the log record's exc_info. Blank for log records without an exception.
    exception_type = models.CharField(max_length=255, blank=True)
    exception_message = models.TextField(blank=True)
    traceback = models.TextField(blank=True)
    # request context (only present for request-driven errors, not task failures)
    method = models.CharField(max_length=8, blank=True)
    path = models.CharField(max_length=512, blank=True)
    # user FK for live display; SET_NULL preserves the error on user deletion
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="error_events",
    )
    user_email = models.EmailField(max_length=255, blank=True)
    app_version = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-timestamp"]
        verbose_name = "Foutmelding"
        verbose_name_plural = "Foutmeldingen"
        # Supports the monitoring handler's throttle lookup on
        # (exception_type, path, recent timestamp).
        indexes = [models.Index(fields=["exception_type", "path", "timestamp"])]

    def __str__(self):
        return f"{self.level} {self.logger_name}: {self.message[:80]}"

    @property
    def short_description(self) -> str:
        """Compact label for the table: the exception type, or the log message."""
        return self.exception_type or self.message


class OrganizationType(models.Model):
    name = models.CharField(max_length=100)
    label = models.CharField(max_length=100)

    def __str__(self):
        return f"{self.label} ({self.name})"


class OrganizationUnit(models.Model):
    """Hierarchical organization model for Dutch government organizations."""

    # URL-facing identifier; the integer PK is never exposed in URLs (used as a filter value).
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    # === Basic fields ===
    name = models.CharField(max_length=200, verbose_name="Naam")
    label = models.CharField(max_length=200, blank=True)
    abbreviations = models.JSONField(  # first in list is main abbreviation
        default=list,
        blank=True,
        verbose_name="Afkortingen",
        help_text='Lijst van afkortingen, bijv. ["BZK", "MinBZK"]',
    )
    organization_types = models.ManyToManyField("OrganizationType", blank=True)
    # The primary type: the overheid.nl breadcrumb category (first-listed in the
    # source).
    main_type = models.ForeignKey(
        "OrganizationType",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    related_ministry_tooi = models.CharField(
        max_length=200,
        default="",
        validators=[
            RegexValidator(
                regex=r"^https://identifier\.overheid\.nl/tooi/",
                message="TOOI identifier moet een URI zijn (https://identifier.overheid.nl/tooi/...)",
            )
        ],
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
        verbose_name="Bovenliggende organisatie",
    )

    # === External identifiers ===
    # TOOI: primary identifier for sync with organisaties.overheid.nl
    tooi_identifier = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        unique=True,
        validators=[
            RegexValidator(
                regex=r"^https://identifier\.overheid\.nl/tooi/",
                message="TOOI identifier moet een URI zijn (https://identifier.overheid.nl/tooi/...)",
            )
        ],
        verbose_name="TOOI-identifier",
        help_text=(
            "Unieke URI uit organisaties.overheid.nl (bijv. "
            "'https://identifier.overheid.nl/tooi/id/oorg/oorg10264'). "
            "Zie: https://standaarden.overheid.nl/tooi/"
        ),
    )
    # OIN: optional, for PKIoverheid digital authentication
    oin_number = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        unique=True,
        validators=[RegexValidator(regex=r"^\d{20}$", message="OIN moet exact 20 cijfers zijn")],
        verbose_name="OIN-nummer",
        help_text=(
            "Organisatie Identificatienummer - uniek 20-cijferig nummer uit het "
            "Logius OIN-register. Wordt gebruikt voor digitale communicatie (PKIoverheid). "
            "Niet verplicht. Zie: https://oinregister.logius.nl"
        ),
    )
    system_id = models.CharField(
        max_length=20,
        default="",
        help_text=("SysteemId - gebruikt op organisatie.overheid.nl voor resources"),
    )
    # Source URL: link to organisaties.overheid.nl page
    source_url = models.URLField(
        default="",
        verbose_name="Bronpagina",
        help_text=(
            "URL naar de pagina op organisaties.overheid.nl. "
            "Als deze is gevuld, komt de organisatie uit een externe bron "
            "en zijn de gegevens niet bewerkbaar."
        ),
    )

    # === Status ===
    end_date = models.DateField(
        null=True,
        blank=True,
        verbose_name="Einddatum",
        help_text="Datum waarop de organisatie is opgeheven.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Organisatie-eenheid"
        verbose_name_plural = "Organisatie-eenheden"
        indexes = [
            models.Index(fields=["parent"]),
            models.Index(fields=["end_date"]),
        ]

    def __str__(self):
        if self.abbreviation:
            return f"{self.name} ({self.abbreviation})"
        return self.name

    @property
    def abbreviation(self) -> str:
        """Return the first abbreviation, or empty string if none."""
        if self.abbreviations and len(self.abbreviations) > 0:
            return self.abbreviations[0]
        return ""

    @property
    def short_name(self) -> str:
        """The short form for tight spots: abbreviation, else label, else name."""
        return self.abbreviation or self.label or self.name


class OrganizationUnitRole(models.TextChoices):
    """Role of an organization unit in relation to an assignment."""

    PRIMARY = "PRIMARY", "Primaire opdrachtgever"
    INVOLVED = "INVOLVED", "Betrokken partij"


class AssignmentOrganizationUnit(models.Model):
    """Through table between Assignment and OrganizationUnit with role.

    Each assignment can have multiple organization units with different roles:
    - PRIMARY: The main client responsible for the assignment (max 1 per assignment)
    - INVOLVED: Other organizations involved in the assignment
    """

    assignment = models.ForeignKey("Assignment", on_delete=models.CASCADE, related_name="organization_relations")
    organization = models.ForeignKey("OrganizationUnit", on_delete=models.PROTECT, related_name="assignment_relations")
    role = models.CharField(
        max_length=20,
        choices=OrganizationUnitRole,
        default=OrganizationUnitRole.PRIMARY,
        verbose_name="Rol",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["assignment"],
                condition=models.Q(role="PRIMARY"),
                name="unique_primary_per_assignment",
            )
        ]

    def __str__(self):
        return f"{self.assignment.name} - {self.organization.name}"


TASK_STATUS = {
    "pending": "Pending",
    "running": "Running",
    "completed": "Completed",
    "failed": "Failed",
}


class Task(models.Model):
    """Model for tracking long-running background tasks."""

    command = models.CharField(max_length=100, db_index=True, help_text="Management command name to execute")
    label = models.CharField(
        max_length=100,
        blank=True,
        help_text="Human-readable task name, snapshotted at creation (falls back to command when empty)",
    )
    status = models.CharField(max_length=20, choices=TASK_STATUS, default="pending", db_index=True)
    result = models.JSONField(null=True, blank=True, help_text="Result data from the command execution")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="tasks")
    timeout_minutes = models.IntegerField(help_text="Task timeout in minutes")
    error_message = models.TextField(blank=True, help_text="Error message if task failed")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.command} ({self.status}) - {self.created_at}"

    def is_expired(self) -> bool:
        """Check if a running task has exceeded its timeout."""
        if self.status != "running" or not self.started_at:
            return False
        timeout_delta = timezone.timedelta(minutes=self.timeout_minutes)
        return timezone.now() > self.started_at + timeout_delta
